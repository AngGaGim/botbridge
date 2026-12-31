"""WeCom WebSocket adapter. The public SDK owns the socket, heartbeat and ACKs."""

import asyncio
import base64
import hashlib
import logging
import uuid
from urllib.parse import urlsplit

import httpx
from aibot import WSClient, WSClientOptions, decrypt_file, generate_req_id

from ..models import MAX_BYTES, BridgeError, Capabilities, LoginRequired, Media, incoming
from .base import Adapter


class QuietLogger:
    """The upstream debug logger can include entire customer messages."""

    def ignore(self, *args, **kwargs):
        pass

    debug = info = warn = error = ignore


def normalize(bot, frame):
    body = frame["body"]
    sender = body.get("from", {}).get("userid", "")
    chat = body.get("chatid") or sender
    kind = body.get("msgtype", "")
    parts = body.get("mixed", {}).get("msg_item", []) if kind == "mixed" else [body]
    texts = []
    files = []
    for part in parts:
        t = part.get("msgtype")
        obj = part.get(t) or {}
        if t in ("voice", "text"):
            texts.append(obj.get("content", ""))
        if t in ("image", "file", "voice", "video") and obj.get("url"):
            files.append(
                {
                    "name": obj.get("filename") or t,
                    "type": t,
                    "url": obj["url"],
                    "key": obj.get("aeskey"),
                }
            )
    req = frame["headers"]["req_id"]
    timestamp = float(body.get("create_time") or 0)
    if timestamp > 1e11:
        timestamp /= 1000
    return incoming(
        bot,
        str(body.get("msgid") or req),
        chat,
        sender,
        "\n".join(texts),
        files,
        {"req_id": req},
        kind,
        timestamp,
    )


class WeComAdapter(Adapter):
    platform = "wecom"
    capabilities = Capabilities(streaming=True)

    def __init__(self, bot_id: str, secret: str):
        if not bot_id.strip() or not secret.strip():
            raise ValueError("Missing WeCom credentials")
        self.account = bot_id
        self._secret = secret
        self.client = None

    async def run(self, bot):
        # One supervisor owns retries; don't start another reconnect loop inside the SDK.
        client = WSClient(
            WSClientOptions(
                bot_id=self.account,
                secret=self._secret,
                max_reconnect_attempts=0,
                logger=QuietLogger(),
            )
        )
        self.client = client
        events = asyncio.Queue(maxsize=512)

        def enqueue(kind, value=None):
            try:
                events.put_nowait((kind, value))
            except asyncio.QueueFull:
                logging.getLogger("botbridge").error("WeCom event queue full for %s", bot.name)

        client.on("authenticated", lambda: enqueue("ready"))
        client.on("error", lambda exc: enqueue("error", exc))
        client.on("disconnected", lambda *_: enqueue("disconnected"))
        client.on("message", lambda frame: enqueue("frame", frame))
        pending = set()

        async def process(frame):
            try:
                await bot.receive(normalize(bot, frame))
            except Exception as exc:
                await bot.emit("error", exc)

        try:
            await client.connect()
            while True:
                if bot.status == "connected":
                    # A normal WebSocket close can end the SDK iterator without an event.
                    try:
                        kind, data = await asyncio.wait_for(events.get(), 5)
                    except TimeoutError:
                        if not client.is_connected:
                            raise BridgeError("Socket closed") from None
                        continue
                else:
                    kind, data = await asyncio.wait_for(events.get(), 20)
                if kind == "ready":
                    await bot.ready()
                elif kind == "frame":
                    if len(pending) >= 64:
                        await asyncio.wait(pending, return_when=asyncio.FIRST_COMPLETED)
                    task = asyncio.create_task(process(data))
                    pending.add(task)
                    task.add_done_callback(pending.discard)
                elif kind == "error" and "Authentication failed" in str(data):
                    raise LoginRequired("WeCom authentication failed")
                else:
                    raise BridgeError("WeCom connection interrupted")
        finally:
            client.disconnect()
            self.client = None
            for task in pending:
                task.cancel()
            await asyncio.gather(*pending, return_exceptions=True)

    def _connected(self):
        if self.client is None:
            raise BridgeError("Socket unavailable")
        return self.client

    async def stream(self, context, stream_id, content, finish):
        frame = {"headers": {"req_id": context["req_id"]}}
        await self._connected().reply_stream(frame, stream_id, content, finish)

    async def _upload(self, media):
        client = self._connected()

        async def command(step, body):
            cmd = "aibot_upload_media_" + step
            ack = await client.reply({"headers": {"req_id": generate_req_id(cmd)}}, body, cmd)
            return ack.get("body") or {}

        size = 512 * 1024
        total = len(media.data)
        init = await command(
            "init",
            {
                "type": media.type,
                "filename": media.name,
                "total_size": total,
                "total_chunks": (total + size - 1) // size,
                "md5": hashlib.md5(media.data, usedforsecurity=False).hexdigest(),
            },
        )
        upload_id = init["upload_id"]
        for start in range(0, total, size):
            await command(
                "chunk",
                {
                    "upload_id": upload_id,
                    "chunk_index": start // size,
                    "base64_data": base64.b64encode(media.data[start : start + size]).decode(),
                },
            )
        result = await command("finish", {"upload_id": upload_id})
        return result["media_id"]

    async def send(self, chat, content, context):
        client = self._connected()
        if isinstance(content, Media):
            media_id = await self._upload(content)
            body = {"msgtype": content.type, content.type: {"media_id": media_id}}
            if context.get("req_id"):
                await client.reply({"headers": {"req_id": context["req_id"]}}, body)
            else:
                await client.send_message(chat, body)
        elif context.get("req_id"):
            await self.stream(context, uuid.uuid4().hex, content, True)
        else:
            await client.send_message(
                chat, {"msgtype": "markdown", "markdown": {"content": content}}
            )

    async def download(self, file):
        url = urlsplit(file["url"])
        if url.scheme != "https" or not (url.hostname or "").endswith(
            (".qq.com", ".wecom.work", ".qpic.cn")
        ):
            raise BridgeError("Untrusted WeCom media origin")
        async with httpx.AsyncClient(timeout=20, trust_env=False) as client:
            async with client.stream("GET", file["url"]) as response:
                response.raise_for_status()
                buf = bytearray()
                async for chunk in response.aiter_bytes():
                    buf.extend(chunk)
                    if len(buf) > MAX_BYTES + 1024:
                        raise BridgeError("Attachment too large")
        return decrypt_file(bytes(buf), file["key"]) if file["key"] else bytes(buf)
