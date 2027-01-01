import asyncio
import secrets
from contextlib import asynccontextmanager
from pathlib import Path
from unittest.mock import AsyncMock

import httpx
import pytest
from test_runtime import Dummy, message

import botbridge
from botbridge import BotManager, BridgeError, Capabilities, Media, MemoryStore
from botbridge.models import incoming
from botbridge.server import create_app


@asynccontextmanager
async def console(tmp_path, monkeypatch, days=7):
    key = secrets.token_hex(24)
    monkeypatch.setenv("BOTBRIDGE_HISTORY_DB", str(tmp_path / "transcript.sqlite3"))
    monkeypatch.setenv("BOTBRIDGE_HISTORY_DAYS", str(days))
    manager = BotManager(store=MemoryStore())
    bot = manager.register("local", Dummy())
    app = create_app(manager, api_key=key)
    async with app.router.lifespan_context(app):
        await asyncio.sleep(0)
        async with httpx.AsyncClient(
            transport=httpx.ASGITransport(app=app),
            base_url="http://test",
            headers={"Authorization": "Bearer " + key},
        ) as client:
            yield client, bot


async def test_off_by_default_and_auth(tmp_path, monkeypatch):
    async with console(tmp_path, monkeypatch, 0) as (c, b):
        assert (await c.get("/v1/console")).json()["history_days"] == 0
        assert (await c.get("/v1/conversations")).status_code == 409
        for path in (
            "console",
            "conversations",
            "messages/search?q=a",
            "attachments",
            "attachments/ref/0",
        ):
            assert (
                await c.get("/v1/" + path, headers={"Authorization": "Bearer wrong"})
            ).status_code == 401
        await b.receive(message(b))
        assert not list(tmp_path.iterdir())


async def test_history_and_preferences(tmp_path, monkeypatch):
    async with console(tmp_path, monkeypatch) as (c, b):
        one = message(b)
        await b.receive(one)
        await b.receive(one)
        await one.reply("中文回复")
        (thread,) = (await c.get("/v1/conversations")).json()
        assert thread["total"] == 2 and thread["unread"] == 1
        path = "/v1/conversations/" + thread["thread"]
        await c.patch(path, json={"seen": thread["latest"], "pinned": True})
        (latest,) = (await c.get(path + "/messages?limit=1")).json()
        assert latest["text"] == "中文回复" and latest["outgoing"] == 1
        (previous,) = (await c.get(path + "/messages", params={"before": latest["seq"]})).json()
        assert previous["text"] == "hello" and previous["id"] == one.id
        assert (await c.get("/v1/conversations/search", params={"q": "中文"})).json() == [
            thread["thread"]
        ]
        assert (await c.post(path + "/messages", json={"text": "hello user"})).is_success
        assert b.adapter.calls[-1][1] == "hello user"
        assert (await c.get("/v1/messages/search?q=hello")).json()[0]["text"] == "hello user"
    async with console(tmp_path, monkeypatch) as (c, b):
        (restored,) = (await c.get("/v1/conversations")).json()
        assert restored["total"] == 3 and restored["pinned"] and not restored["unread"]
        b.adapter.account = "another"
        assert (await c.post(path + "/messages", json={"text": "blocked"})).status_code == 409
        assert not b.adapter.calls


async def test_media_without_provider_secrets(tmp_path, monkeypatch):
    async with console(tmp_path, monkeypatch) as (c, b):
        b.adapter.download = AsyncMock(return_value=b"from provider")
        msg = incoming(
            b,
            "img",
            "user",
            "sender",
            "",
            [{"type": "file", "name": "demo.txt", "key": "secret_key", "url": "secret_url"}],
            {"token": "secret_token"},
        )
        await b.receive(msg)
        await b.send("user", Media(type="image", name="picture.png", data=b"outbound-data"))
        listing = await c.get("/v1/attachments")
        assert "secret_" not in listing.text
        entry, other = listing.json()
        assert entry["attachments"][0]["size"] == len(b"outbound-data")
        for row, payload in [(entry, b"outbound-data"), (other, b"from provider")]:
            res = await c.get(f"/v1/attachments/{row['id']}/0")
            assert res.content == payload and res.headers["cache-control"] == "no-store"
    db = (tmp_path / "transcript.sqlite3").read_bytes()
    assert b"secret_" not in db and b"outbound-data" not in db
    async with console(tmp_path, monkeypatch) as (c, _):
        assert not (await c.get("/v1/attachments")).json()[0]["attachments"][0]["available"]
        assert (await c.get(f"/v1/attachments/{entry['id']}/0")).status_code == 409


async def test_only_submitted_messages_and_final_stream(tmp_path, monkeypatch):
    async with console(tmp_path, monkeypatch) as (c, b):
        b.adapter.send = AsyncMock(side_effect=TimeoutError())
        with pytest.raises(BridgeError):
            await b.send("user", "unsent")
        assert (await c.get("/v1/conversations")).json() == []
        b.capabilities = Capabilities(streaming=True)
        b.adapter.stream = AsyncMock()
        m = message(b)
        async with m.reply_stream() as stream:
            await stream.write("part1")
            await stream.write("part2")
        (thread,) = (await c.get("/v1/conversations")).json()
        assert thread["total"] == 1 and thread["text"] == "part1part2"


async def test_retention_and_isolation(tmp_path, monkeypatch):
    async with console(tmp_path, monkeypatch) as (c, b):
        second = b.manager.register("other", Dummy())
        for bot in [b, second]:
            await bot.receive(message(bot))
        assert len((await c.get("/v1/conversations")).json()) == 2
        store = b.manager.history
        await store.db.execute("UPDATE messages SET recorded=0 WHERE bot='other'")
        store.next_sweep = 0
        (row,) = (await c.get("/v1/conversations")).json()
        assert row["bot"] == "local"
        assert len(await store.rows("SELECT id FROM messages")) == 1


@pytest.mark.skipif(
    not (Path(botbridge.__file__).parent / "static/index.html").is_file(),
    reason="build the console first",
)
async def test_console_mount(tmp_path, monkeypatch):
    async with console(tmp_path, monkeypatch) as (c, _):
        assert (await c.get("/")).headers["location"] == "/console/"
        index = await c.get("/console/")
        assert index.status_code == 200 and "/console/assets/" in index.text
        assert (await c.get("/console/logo.svg")).is_success
        assert (await c.get("/console/../server.py")).status_code == 404
