import asyncio
import json
import secrets
from unittest.mock import AsyncMock

import httpx
import pytest
from test_runtime import Dummy, message

from botbridge import BotManager, MemoryStore
from botbridge.server import create_app
from botbridge.webhook import Webhook, signature


@pytest.fixture
async def gateway():
    manager = BotManager(store=MemoryStore())
    bot = manager.register("test", Dummy())
    key = secrets.token_urlsafe(32)
    app = create_app(manager, api_key=key)
    async with app.router.lifespan_context(app):
        await asyncio.sleep(0)
        async with httpx.AsyncClient(
            transport=httpx.ASGITransport(app=app),
            base_url="http://test",
            headers={"Authorization": "Bearer " + key},
        ) as client:
            yield client, bot


async def test_auth_and_redaction(gateway):
    client, _ = gateway
    assert (await client.get("/health")).status_code == 200
    assert (
        await client.get("/v1/bots", headers={"Authorization": "Bearer invalid"})
    ).status_code == 401
    for body in (
        {"id": "invalid name", "platform": "wecom"},
        {"id": "valid", "platform": "wecom", "bot_id": "a"},
    ):
        result = await client.post("/v1/bots", json={**body, "secret": "private"})
        assert result.status_code in (422, 201) and "private" not in result.text
    assert "private" not in (await client.get("/v1/bots")).text


async def test_bots(gateway):
    client, _ = gateway
    payload = {"id": "me", "platform": "ilink"}
    created = await client.post("/v1/bots", json=payload)
    assert created.status_code == 201
    login = created.json()["login_id"]
    assert (await client.get(f"/v1/logins/{login}")).json()["phase"] == "idle"
    assert (await client.post("/v1/bots", json=payload)).status_code == 409
    assert (await client.get("/v1/bots/me/capabilities")).json()["qr_login"]
    assert (await client.delete("/v1/bots/me")).status_code == 200
    assert (await client.get("/v1/bots/me")).status_code == 404
    assert (await client.post("/v1/bots/test/stop")).json()["status"] == "stopped"
    assert (await client.post("/v1/bots/test/start")).status_code == 200


async def test_reply_and_send(gateway):
    client, bot = gateway
    msg = message(bot)
    await bot.receive(msg)
    assert (
        await client.post(f"/v1/messages/{msg.id}/reply", json={"text": "yes"})
    ).status_code == 200
    assert bot.adapter.calls[-1][2]["req_id"] == "m"
    url = "/v1/bots/test/messages"
    assert (await client.post(url, json={"chat_id": "u", "text": "new"})).status_code == 200
    assert bot.adapter.calls[-1][2] == {}
    assert (await client.post(url, json={"chat_id": "u", "path": "/etc/passwd"})).status_code == 422
    resp = await client.post("/v1/media", files={"file": ("a.pdf", b"data")})
    assert resp.status_code == 201
    out = await client.post(
        url, json={"chat_id": "u", "type": "file", "media_id": resp.json()["media_id"]}
    )
    assert out.status_code == 200 and bot.adapter.calls[-1][1].data == b"data"


async def test_webhook(monkeypatch):
    secret = secrets.token_hex(16)
    webhook = Webhook("https://example.invalid/events", secret)
    manager = BotManager(store=MemoryStore())
    webhook.bind(manager)
    msg = message(manager.register("test", Dummy()))
    post = AsyncMock(side_effect=[httpx.Response(503), httpx.Response(204)])
    monkeypatch.setattr(httpx.AsyncClient, "post", post)
    monkeypatch.setattr(asyncio, "sleep", AsyncMock())
    await msg._bot.receive(msg)
    first, last = post.await_args_list
    assert first.kwargs["content"] == last.kwargs["content"]
    raw = last.kwargs["content"]
    assert json.loads(raw)["event_id"] == msg.id and b"req_id" not in raw
    headers = last.kwargs["headers"]
    assert headers["X-BotBridge-Signature"] == signature(
        secret, headers["X-BotBridge-Timestamp"], raw
    )


def test_reject_unsafe_config():
    with pytest.raises(ValueError):
        create_app(api_key="short")
    with pytest.raises(ValueError):
        Webhook("http://example.invalid", "a" * 32)


async def test_gateway_qr(gateway, monkeypatch):
    from types import SimpleNamespace

    from botbridge.adapters import ilink

    monkeypatch.setattr(
        ilink,
        "fetch_qr_code",
        lambda _: SimpleNamespace(qrcode="test", qrcode_img_content="scan me"),
    )
    monkeypatch.setattr(ilink, "poll_qr_status", lambda *_: SimpleNamespace(status="wait"))
    client, bot = gateway
    await client.post("/v1/bots", json={"id": "personal", "platform": "ilink"})
    ready = asyncio.Event()

    @bot.manager.on("qrcode")
    async def qr(_):
        ready.set()

    response = await client.post("/v1/bots/personal/login")
    await asyncio.wait_for(ready.wait(), 2)
    url = "/v1/logins/" + response.json()["login_id"] + "/qr.svg"
    svg = await client.get(url)
    assert svg.status_code == 200 and "<svg" in svg.text
    assert svg.headers["Cache-Control"] == "no-store"
    assert (await client.get(url, headers={"Authorization": "Bearer invalid"})).status_code == 401
