"""Exercise the actual installed SDKs at their HTTP and socket boundaries."""

import asyncio
import json
from unittest.mock import AsyncMock

import httpx
import openilink
import pytest

from botbridge import Bot, BridgeError, Media, MemoryStore
from botbridge.adapters import ILinkAdapter, WeComAdapter, ilink, wecom


async def until(predicate):
    async with asyncio.timeout(3):
        while not predicate():  # noqa: ASYNC110 - poll the external SDK boundary
            await asyncio.sleep(0.01)


async def test_qr_echo_checkpoint_restart(monkeypatch):
    calls = []

    def request(method, url, **opts):
        path = url.split("?")[0].split("/")[-1]
        body = json.loads(opts.get("content") or b"{}")
        calls.append((path, body))
        if path == "get_bot_qrcode":
            data = {"qrcode": "ref", "qrcode_img_content": "scan-me"}
        elif path == "get_qrcode_status":
            data = {"status": "confirmed", "ilink_bot_id": "id", "bot_token": "temporary"}
        elif path == "getupdates":
            record = {
                "message_type": 1,
                "message_id": 88,
                "from_user_id": "u",
                "context_token": "replyref",
                "item_list": [{"type": 1, "text_item": {"text": "你好"}}],
            }
            data = {
                "ret": 0,
                "get_updates_buf": "next",
                "msgs": [record, record] if not body["get_updates_buf"] else [],
            }
        elif path == "sendmessage":
            data = {"ret": 0}
        else:
            raise AssertionError(path)
        return httpx.Response(200, json=data, request=httpx.Request(method, url))

    monkeypatch.setattr(httpx, "request", request)
    store = MemoryStore()
    seen = []
    bot = Bot(ILinkAdapter(show_qr=False), store=store)

    @bot.on_text()
    async def echo(msg):
        seen.append(msg)
        await msg.reply(msg.text)

    try:
        await bot.start()
        await until(lambda: "cursor:" + bot.scope in store.data)
        assert len(seen) == 1
        assert "replyref" not in seen[0].model_dump_json()
        sent = [b["msg"] for name, b in calls if name == "sendmessage"]
        assert len(sent) == 1 and sent[0]["context_token"] == "replyref"
        assert sent[0]["item_list"][0]["text_item"]["text"] == "你好"
    finally:
        await bot.stop()
    calls.clear()
    bot = Bot(ILinkAdapter(show_qr=False), store=store)
    try:
        await bot.start()
        await until(lambda: len(calls) > 0)
        assert calls[0][0] == "getupdates" and calls[0][1]["get_updates_buf"] == "next"
        await bot.send("u", "new")
        with pytest.raises(BridgeError):
            await bot.send("other", "no")
    finally:
        await bot.stop()


async def test_expiry(monkeypatch):
    store = MemoryStore()
    await store.put(
        "login:ilink", {"token": "old", "account": "one", "url": "https://ilinkai.weixin.qq.com"}
    )
    bot = Bot(ILinkAdapter(show_qr=False), store=store)
    monkeypatch.setattr(
        bot.adapter.client, "get_updates", lambda _: openilink.GetUpdatesResp(errcode=-14)
    )
    await bot.start()
    await until(lambda: bot.adapter.phase == "expired")
    assert await store.get("login:ilink") is None
    assert bot.status == "login_required"
    await bot.stop()


@pytest.mark.parametrize("kind", ["image", "file"])
async def test_ilink_media(kind, monkeypatch):
    adapter = ILinkAdapter()
    output = []
    monkeypatch.setattr(adapter.client, "upload_file", lambda data, to, kind: "uploaded")
    monkeypatch.setattr(
        adapter.client,
        "send_image" if kind == "image" else "send_file_attachment",
        lambda *args: output.append(args),
    )
    await adapter.send("c", Media(name="a.png", type=kind, data=b"abc"), {"token": "t"})
    assert output[0][:2] == ("c", "t") and output[0][-1] == "uploaded"


class Socket:
    open = True

    def __init__(self):
        self.sent = []
        self.frames = asyncio.Queue()

    def __aiter__(self):
        return self

    async def __anext__(self):
        return await self.frames.get()

    async def send(self, raw):
        frame = json.loads(raw)
        self.sent.append(frame)
        body = {"upload_id": "up", "media_id": "media"}
        await self.frames.put(json.dumps({"headers": frame["headers"], "body": body, "errcode": 0}))

    async def close(self, **kwargs):
        self.open = False


def frame():
    return {
        "cmd": "aibot_msg_callback",
        "headers": {"req_id": "req"},
        "body": {
            "msgid": "msg",
            "msgtype": "text",
            "from": {"userid": "u"},
            "chatid": "group",
            "text": {"content": "hey"},
        },
    }


async def test_real_wecom_sdk_stream_file_and_ack(monkeypatch):
    socket = Socket()
    monkeypatch.setattr("websockets.connect", AsyncMock(return_value=socket))
    bot = Bot(WeComAdapter("account", "mock"), store=MemoryStore())
    errors = []

    @bot.on_error()
    async def error(exc):
        errors.append(exc)

    @bot.on_text()
    async def handle(msg):
        assert msg.chat.id == "group" and msg.sender.id == "u"
        async with msg.reply_stream() as stream:
            await stream.write("A")
            await stream.write("B")

    try:
        await bot.start()
        await until(lambda: bot.status == "connected")
        assert socket.sent[0]["cmd"] == "aibot_subscribe"
        await socket.frames.put(json.dumps(frame()))
        await until(lambda: len(socket.sent) >= 4 or errors)
        assert not errors
        chunks = [f["body"]["stream"] for f in socket.sent[1:4]]
        assert [v["content"] for v in chunks] == ["A", "AB", "AB"]
        assert chunks[-1]["finish"] and len({v["id"] for v in chunks}) == 1
        await bot.send("group", Media(type="file", name="report.pdf", data=b"a" * 530000))
        assert [x["cmd"] for x in socket.sent[4:]] == [
            "aibot_upload_media_init",
            "aibot_upload_media_chunk",
            "aibot_upload_media_chunk",
            "aibot_upload_media_finish",
            "aibot_send_msg",
        ]
        assert socket.sent[-1]["body"]["file"]["media_id"] == "media"
    finally:
        await bot.stop()


async def test_mixed_download(tmp_path, monkeypatch):
    data = frame()
    data["body"].update(
        msgtype="mixed",
        mixed={
            "msg_item": [
                {"msgtype": "text", "text": {"content": "hi"}},
                {
                    "msgtype": "file",
                    "file": {
                        "url": "https://example.invalid/private",
                        "aeskey": "privatekey",
                        "filename": "../../bad",
                    },
                },
            ]
        },
    )
    bot = Bot(WeComAdapter("id", "secret"), store=MemoryStore())
    msg = wecom.normalize(bot, data)
    assert "private" not in msg.model_dump_json()
    with pytest.raises(BridgeError):
        await msg.download(tmp_path)
    monkeypatch.setattr(bot.adapter, "download", AsyncMock(return_value=b"ok"))
    path = await msg.download(tmp_path)
    assert path.parent == tmp_path and path.read_bytes() == b"ok"


def test_http_provider_error(monkeypatch):
    monkeypatch.setattr(
        httpx,
        "request",
        lambda *a, **k: httpx.Response(
            200, json={"errcode": 3}, request=httpx.Request("POST", "https://example.invalid")
        ),
    )
    with pytest.raises(openilink.APIError):
        ilink.CheckedHTTP().do("POST", "https://example.invalid")


async def test_slow_handler_does_not_block_next_poll(monkeypatch):
    store = MemoryStore()
    await store.put(
        "login:ilink", {"token": "test", "account": "one", "url": "https://ilinkai.weixin.qq.com"}
    )
    bot = Bot(ILinkAdapter(show_qr=False), store=store)

    def updates(cursor):
        if cursor == "second":
            return openilink.GetUpdatesResp(get_updates_buf=cursor)
        name = "second" if cursor else "first"
        msg = openilink.WeixinMessage(
            message_id=12, from_user_id=name, message_type=openilink.MessageType.USER
        )
        return openilink.GetUpdatesResp(msgs=[msg], get_updates_buf=name)

    monkeypatch.setattr(bot.adapter.client, "get_updates", updates)
    release = asyncio.Event()

    @bot.on_message()
    async def handle(msg):
        if msg.chat.id == "first":
            await release.wait()
        else:
            release.set()

    try:
        await bot.start()
        await asyncio.wait_for(release.wait(), 2)
        await until(
            lambda: store.data.get("cursor:" + bot.scope, (0, {}))[1].get("value") == "second"
        )
    finally:
        await bot.stop()
