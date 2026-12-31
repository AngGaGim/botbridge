import asyncio
import os
import secrets
from unittest.mock import AsyncMock

import httpx
import pytest

from botbridge import BotManager, BridgeError, MemoryStore, RedisStore, SQLiteStore
from botbridge.adapters import Adapter
from botbridge.models import incoming


class Dummy(Adapter):
    platform = "dummy"
    account = "test"

    def __init__(self):
        self.calls = []

    async def run(self, bot):
        await bot.ready()
        await asyncio.Event().wait()

    async def send(self, chat, content, context):
        self.calls.append((chat, content, context))


def message(bot, chat="u", mid="m"):
    return incoming(bot, mid, chat, chat, "hello", [], {"req_id": mid})


async def test_parallel_order_and_duplicate():
    manager = BotManager(store=MemoryStore())
    bot = manager.register("a", Dummy())
    other = manager.register("b", Dummy())
    received = []
    release = asyncio.Event()

    @manager.on_message()
    async def handle(msg):
        if msg.chat.id == "first" and msg._context["req_id"] == "1":
            await release.wait()
        else:
            release.set()
        received.append((msg.chat.id, msg._context["req_id"]))

    async with asyncio.timeout(2):
        await asyncio.gather(
            bot.receive(message(bot, "first", "1")),
            bot.receive(message(bot, "first", "2")),
            bot.receive(message(bot, "first", "2")),
            bot.receive(message(bot, "next", "3")),
        )
    assert received == [("next", "3"), ("first", "1"), ("first", "2")]
    assert message(bot).id != message(other).id


async def test_isolation_and_account_change():
    manager = BotManager(store=MemoryStore())
    a = manager.register("one", Dummy())
    b = manager.register("two", Dummy())
    await a.ready()
    await b.ready()
    m = message(a)
    await a.receive(m)
    await manager.reply(m.id, "yes")
    assert a.adapter.calls[0][2]["req_id"] == "m"
    assert b.adapter.calls == []
    a.adapter.account = "different"
    with pytest.raises(BridgeError):
        await manager.reply(m.id, "wrong account")
    with pytest.raises(BridgeError):
        m.reply_stream()


async def test_retry_only_connect(monkeypatch):
    bot = BotManager(store=MemoryStore()).register("one", Dummy())
    await bot.ready()
    monkeypatch.setattr(asyncio, "sleep", AsyncMock())
    bot.adapter.send = AsyncMock(side_effect=[httpx.ConnectError("unreachable"), None])
    await bot.send("u", "ok")
    assert bot.adapter.send.await_count == 2
    bot.adapter.send = AsyncMock(side_effect=httpx.ReadTimeout("uncertain"))
    with pytest.raises(BridgeError, match="unconfirmed"):
        await bot.send("u", "ok")
    assert bot.adapter.send.await_count == 1


async def test_reconnect_and_idempotent_stop():
    bot = BotManager(store=MemoryStore()).register("one", Dummy())
    ready = asyncio.Event()
    calls = []

    async def run(b):
        calls.append(1)
        if len(calls) == 1:
            raise ConnectionError
        await b.ready()
        ready.set()
        await asyncio.Event().wait()

    bot.adapter.run = run
    try:
        await asyncio.gather(bot.start(), bot.start())
        await asyncio.wait_for(ready.wait(), 3)
        assert len(calls) == 2
    finally:
        await asyncio.gather(bot.stop(), bot.stop())
    assert bot.status == "stopped"


async def test_sqlite_reopen(tmp_path):
    path = tmp_path / "state.sqlite3"
    store = SQLiteStore(path)
    await store.put("abc", {"value": "hello"})
    await store.close()
    store = SQLiteStore(path)
    try:
        assert (await store.get("abc"))["value"] == "hello"
        assert path.stat().st_mode & 0o077 == 0
        await store.put("expired", {}, -1)
        assert await store.get("expired") is None
        await store.delete("abc")
        assert await store.get("abc") is None
    finally:
        await store.close()


@pytest.mark.skipif(not os.getenv("TEST_REDIS_URL"), reason="requires disposable Redis")
async def test_redis():
    store = RedisStore(os.environ["TEST_REDIS_URL"], prefix="tests:" + secrets.token_hex(12))
    try:
        await store.put("test", {"a": "b"}, ttl=60)
        assert await store.get("test") == {"a": "b"}
        await store.delete("test")
        assert await store.get("test") is None
    finally:
        await store.close()
