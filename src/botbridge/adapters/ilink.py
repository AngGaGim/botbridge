"""iLink long polling via the upstream OpeniLink SDK."""

import asyncio
import base64
import time
import uuid
from urllib.parse import urlsplit

import httpx
import openilink as sdk
from openilink.auth import fetch_qr_code, poll_qr_status

from ..models import BridgeError, Capabilities, LoginRequired, Media, incoming
from .base import Adapter


class CheckedHTTP:
    """Check application-level errors even on successful HTTP responses."""

    def do(self, method, url, *, headers=None, body=None, timeout=15):
        response = httpx.request(
            method, url, headers=headers, content=body, timeout=timeout, trust_env=False
        )
        if response.status_code in (401, 403):
            raise LoginRequired("iLink authorization expired")
        response.raise_for_status()
        if method == "POST" and response.content:
            data = response.json()
            if data.get("ret") or data.get("errcode"):
                error = sdk.APIError(data.get("ret", 0), data.get("errcode", 0))
                if error.is_session_expired():
                    raise LoginRequired("iLink session expired")
                raise error
        return sdk.Response(status_code=response.status_code, content=response.content)


def normalize(bot, raw):
    files = []
    texts = []
    kinds = []
    for item in raw.item_list:
        if item.text_item:
            kinds.append("text")
            texts.append(item.text_item.text)
        for kind in ("image", "file", "voice", "video"):
            obj = getattr(item, kind + "_item", None)
            if obj is None:
                continue
            kinds.append(kind)
            if kind == "voice" and obj.text:
                texts.append(obj.text)
            if obj.media:
                key = obj.media.aes_key
                if not key and getattr(obj, "aeskey", ""):
                    key = base64.b64encode(obj.aeskey.encode()).decode()
                files.append(
                    {
                        "type": kind,
                        "name": getattr(obj, "file_name", "") or kind,
                        "param": obj.media.encrypt_query_param,
                        "key": key,
                    }
                )
    sender = raw.from_user_id
    mid = str(raw.message_id or raw.client_id or raw.seq or "")
    return incoming(
        bot,
        mid,
        sender,
        sender,
        "\n".join(texts),
        files,
        {"token": raw.context_token},
        "mixed" if len(set(kinds)) > 1 else next(iter(kinds), "unknown"),
        (raw.create_time_ms or 0) / 1000,
    )


class ILinkAdapter(Adapter):
    platform = "ilink"
    capabilities = Capabilities(requires_context=True, qr_login=True)

    def __init__(self, name: str = "", *, show_qr: bool = True):
        self.name = name
        self.show_qr = show_qr
        self.client = sdk.Client(http_doer=CheckedHTTP())
        self.login_id = uuid.uuid4().hex
        self.qr = None
        self.phase = "idle"

    async def _login(self, bot):
        self.phase = "requesting"
        try:
            for _ in range(3):
                qr = await asyncio.to_thread(fetch_qr_code, self.client)
                if not qr.qrcode or not qr.qrcode_img_content:
                    raise BridgeError("Invalid QR response")
                self.qr = qr.qrcode_img_content
                self.phase = "waiting"
                bot.status = "login_required"
                if self.show_qr:
                    import qrcode

                    code = qrcode.QRCode()
                    code.add_data(self.qr)
                    code.print_ascii(invert=True)
                await bot.emit("qrcode", self.qr)
                deadline = time.monotonic() + 180
                while time.monotonic() < deadline:
                    result = await asyncio.to_thread(poll_qr_status, self.client, qr.qrcode)
                    if result.status == "expired":
                        break
                    if result.status in ("scaned", "scanned"):
                        self.phase = "scanned"
                    if result.status == "confirmed" and result.bot_token and result.ilink_bot_id:
                        return {
                            "token": result.bot_token,
                            "account": result.ilink_bot_id,
                            "url": result.baseurl or self.client.base_url,
                        }
                    await asyncio.sleep(0.5)
            self.phase = "expired"
            raise LoginRequired("Request a new iLink QR code")
        finally:
            self.qr = None

    async def run(self, bot):
        key = "login:" + bot.name
        session = await bot.store.get(key)
        if not session:
            session = await self._login(bot)
        url = urlsplit(session["url"])
        if url.scheme != "https" or not (url.hostname or "").endswith(".weixin.qq.com"):
            raise LoginRequired("Untrusted iLink endpoint")
        # Keep outstanding threaded calls bound to their original session.
        self.client.token = session["token"]
        self.client.base_url = session["url"]
        self.account = session["account"]
        self.phase = "confirmed"
        await bot.store.put(key, session)
        cursor_key = "cursor:" + bot.scope
        cursor = (await bot.store.get(cursor_key) or {}).get("value", "")
        try:
            await bot.ready()
            try:
                await self._poll(bot, cursor_key, cursor)
            except* LoginRequired as errors:
                raise LoginRequired("Expired session") from errors
        except LoginRequired:
            await bot.store.delete(key)
            self.phase = "expired"
            self.client = sdk.Client(http_doer=CheckedHTTP())
            raise

    async def _poll(self, bot, cursor_key, cursor):
        # A slow handler should not pause the next long poll. Persist completed
        # batches in receive order, even when later chats finish first.
        pending = asyncio.Queue(maxsize=8)

        async def commit():
            while True:
                tasks, position = await pending.get()
                await asyncio.gather(*tasks)
                if position:
                    await bot.store.put(cursor_key, {"value": position})

        async with asyncio.TaskGroup() as group:
            group.create_task(commit())
            while True:
                try:
                    batch = await asyncio.to_thread(self.client.get_updates, cursor)
                except httpx.ReadTimeout:
                    continue
                if batch.errcode or batch.ret:
                    if sdk.APIError(batch.ret, batch.errcode).is_session_expired():
                        raise LoginRequired("Expired session")
                    raise BridgeError("iLink polling failed")
                tasks = []
                for raw in batch.msgs:
                    if raw.message_type != sdk.MessageType.USER:
                        continue
                    try:
                        msg = normalize(bot, raw)
                    except (ValueError, BridgeError, OverflowError) as exc:
                        await bot.emit("error", exc)
                        continue
                    tasks.append(group.create_task(bot.receive(msg)))
                position = batch.get_updates_buf
                if tasks or (position and position != cursor):
                    await pending.put((tasks, position))
                cursor = position or cursor
                if not tasks:
                    await asyncio.sleep(0.25)

    async def send(self, chat, content, context):
        token = context.get("token")
        if not token:
            raise BridgeError("No valid iLink context; wait for an inbound message")
        if isinstance(content, Media):
            image = content.type == "image"
            kind = sdk.UploadMediaType.IMAGE if image else sdk.UploadMediaType.FILE
            upload = await asyncio.to_thread(self.client.upload_file, content.data, chat, kind)
            if image:
                await asyncio.to_thread(self.client.send_image, chat, token, upload)
            else:
                await asyncio.to_thread(
                    self.client.send_file_attachment, chat, token, content.name, upload
                )
        else:
            await asyncio.to_thread(self.client.send_text, chat, content, token)

    async def download(self, file):
        if not file["param"]:
            raise BridgeError("Missing media reference")
        if file["key"]:
            return await asyncio.to_thread(self.client.download_file, file["param"], file["key"])
        return await asyncio.to_thread(self.client.download_raw, file["param"])
