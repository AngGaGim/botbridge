from __future__ import annotations

import asyncio
import logging
import re
from collections import defaultdict
from weakref import WeakValueDictionary

import httpx

from .adapters.base import Adapter
from .models import MAX_BYTES, BridgeError, LoginRequired, Media, Message, identity
from .storage import SQLiteStore, Store

log = logging.getLogger("botbridge")


class Events:
    def __init__(self):
        self.handlers = defaultdict(list)

    def on(self, event: str):
        def register(handler):
            self.handlers[event].append(handler)
            return handler

        return register

    def on_message(self):
        return self.on("message")

    def on_text(self):
        return self.on("text")

    def on_image(self):
        return self.on("image")

    def on_file(self):
        return self.on("file")

    def on_voice(self):
        return self.on("voice")

    def on_connected(self):
        return self.on("connected")

    def on_disconnected(self):
        return self.on("disconnected")

    def on_error(self):
        return self.on("error")

    def run(self):
        try:
            asyncio.run(self.serve())
        except KeyboardInterrupt:
            pass

    async def serve(self):
        try:
            await self.start()
            await asyncio.Event().wait()
        finally:
            await self.stop()
            await self.store.close()


class Bot(Events):
    def __init__(self, adapter: Adapter, name: str = "", *, store: Store | None = None):
        super().__init__()
        self.name = name or adapter.name or adapter.platform
        if not re.fullmatch(r"[a-zA-Z0-9_-]{1,64}", self.name):
            raise ValueError("Invalid bot name")
        self.adapter = adapter
        self.store = store or SQLiteStore()
        self.capabilities = adapter.capabilities
        self.status = "stopped"
        self.manager = None
        self._runner = None
        self._lifecycle = asyncio.Lock()
        self._locks = WeakValueDictionary()
        self._slots = asyncio.Semaphore(16)

    @property
    def scope(self):
        return identity(self.name, self.adapter.platform, self.adapter.account)

    async def emit(self, event, payload):
        targets = [self] if self.manager is None else [self, self.manager]
        for target in targets:
            for fn in target.handlers.get(event, ()):
                try:
                    await fn(payload)
                except Exception as exc:
                    log.error("Handler failed: %s %s %s", self.name, event, type(exc).__name__)
                    if event != "error":
                        await self.emit("error", exc)

    async def ready(self):
        if self.status != "connected":
            self.status = "connected"
            await self.emit("connected", self)

    async def offline(self, state="reconnecting"):
        was_online = self.status == "connected"
        self.status = state
        if was_online:
            await self.emit("disconnected", self)

    async def receive(self, message: Message):
        """Serialize a conversation, but allow other chats to progress."""
        async with self._locks.setdefault(message.chat.id, asyncio.Lock()), self._slots:
            key = "in:" + message.id
            if await self.store.get(key):
                return
            ctx = {k: v for k, v in message._context.items() if k != "media"}
            record = {"bot": self.name, "chat": message.chat.id, "context": ctx}
            await self.store.put(key, record, 86400)
            if ctx.get("token"):
                await self.store.put("last:" + identity(self.scope, message.chat.id), ctx, 86400)
            if self.manager and self.manager.history:
                await self.manager.history.record(
                    self,
                    message.chat.id,
                    message.text,
                    inbound=message,
                    scope=message._context["scope"],
                )
            await self.emit("message", message)
            await self.emit(message.type, message)

    async def send(self, chat: str, content: str | Media, *, context: dict | None = None):
        if self.status != "connected":
            raise BridgeError("Bot is offline")
        if context is not None and context.get("scope") != self.scope:
            raise BridgeError("Reply belongs to a different account")
        if isinstance(content, Media):
            if (
                content.type not in self.capabilities.media
                or not 0 < len(content.data) <= MAX_BYTES
            ):
                raise BridgeError("Invalid media type or size")
        elif not content.strip():
            raise BridgeError("Empty message")
        original_scope = self.scope
        if self.capabilities.requires_context and not context:
            context = await self.store.get("last:" + identity(self.scope, chat))
        # Only retry connection establishment. A read timeout may follow delivery.
        for attempt in range(3):
            if original_scope != self.scope or self.status != "connected":
                raise BridgeError("Bot connection changed")
            try:
                await self.adapter.send(chat, content, context or {})
                break
            except (httpx.ConnectError, httpx.ConnectTimeout):
                if attempt == 2:
                    raise BridgeError("Connection failed") from None
                await asyncio.sleep(0.5 * 2**attempt)
            except BridgeError:
                raise
            except Exception:
                raise BridgeError("Delivery unconfirmed; do not blindly resend") from None

        # Archive only after provider submission. Storage never triggers a resend.
        await self.archive_outbound(chat, content, original_scope)

    async def archive_outbound(self, chat, content, scope):
        if self.manager and self.manager.history:
            await self.manager.history.record(self, chat, content, scope=scope)

    async def _supervise(self):
        delay = 1
        while True:
            try:
                await self.adapter.run(self)
                raise BridgeError("Listener ended")
            except LoginRequired as exc:
                await self.offline("login_required")
                await self.emit("error", exc)
                return
            except Exception as exc:
                if self.status == "connected":
                    delay = 1
                await self.offline()
                await self.emit("error", exc)
                log.warning("Reconnecting %s in %ss (%s)", self.name, delay, type(exc).__name__)
                await asyncio.sleep(delay)
                delay = min(delay * 2, 30)

    async def start(self):
        async with self._lifecycle:
            if self._runner and not self._runner.done():
                return
            self.status = "starting"
            self._runner = asyncio.create_task(self._supervise(), name=self.name)

    async def stop(self):
        async with self._lifecycle:
            if self._runner:
                self._runner.cancel()
                await asyncio.gather(self._runner, return_exceptions=True)
                self._runner = None
            await self.offline("stopped")


class BotManager(Events):
    def __init__(self, *, store: Store | None = None):
        super().__init__()
        self.store = store or SQLiteStore()
        self.bots: dict[str, Bot] = {}
        self.history = None

    def register(self, name: str, adapter: Adapter) -> Bot:
        if name in self.bots or any(b.adapter is adapter for b in self.bots.values()):
            raise ValueError("Duplicate bot or adapter")
        bot = Bot(adapter, name, store=self.store)
        bot.manager = self
        self.bots[name] = bot
        return bot

    async def start(self):
        for bot in self.bots.values():
            await bot.start()

    async def stop(self):
        await asyncio.gather(*(b.stop() for b in self.bots.values()))

    async def reply(self, message_id: str, content: str | Media):
        record = await self.store.get("in:" + message_id)
        if not record or record["bot"] not in self.bots:
            raise BridgeError("Reply context unavailable")
        await self.bots[record["bot"]].send(record["chat"], content, context=record["context"])
