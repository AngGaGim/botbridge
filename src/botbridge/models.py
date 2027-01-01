from __future__ import annotations

import asyncio
import hashlib
import json
import uuid
from datetime import UTC, datetime
from pathlib import Path
from typing import TYPE_CHECKING, Literal

from pydantic import BaseModel, Field, PrivateAttr

if TYPE_CHECKING:
    from .runtime import Bot

MAX_BYTES = 10 * 1024 * 1024


class BridgeError(Exception):
    """Safe for presentation to a client. Do not pass raw provider errors."""


class LoginRequired(BridgeError):
    pass


class Capabilities(BaseModel):
    streaming: bool = False
    requires_context: bool = False
    qr_login: bool = False
    media: tuple[str, ...] = ("image", "file")


class User(BaseModel):
    id: str


class Chat(BaseModel):
    id: str


class Attachment(BaseModel):
    type: str
    name: str


class Media(Attachment):
    data: bytes = Field(repr=False, exclude=True)

    @classmethod
    async def read(cls, path: str | Path, kind: str):
        path = Path(path)
        if not path.is_file() or not 0 < path.stat().st_size <= MAX_BYTES:
            raise BridgeError("Expected a non-empty file up to 10 MiB")
        return cls(type=kind, name=path.name, data=await asyncio.to_thread(path.read_bytes))


class Message(BaseModel):
    id: str
    platform: str
    bot_id: str
    chat: Chat
    sender: User
    type: Literal["text", "image", "file", "video", "voice", "mixed", "unknown"]
    text: str = ""
    attachments: list[Attachment] = Field(default_factory=list)
    created_at: datetime = Field(default_factory=lambda: datetime.now(UTC))
    _bot: Bot = PrivateAttr()
    _context: dict = PrivateAttr(default_factory=dict)

    async def reply(self, text: str):
        await self._bot.send(self.chat.id, text, context=self._context)

    async def reply_image(self, path: str | Path):
        await self._bot.send(self.chat.id, await Media.read(path, "image"), context=self._context)

    async def reply_file(self, path: str | Path):
        await self._bot.send(self.chat.id, await Media.read(path, "file"), context=self._context)

    async def download(self, directory: str | Path, index: int = 0) -> Path:
        item = self.attachments[index]
        name = Path(item.name.replace(chr(92), "/")).name
        folder = Path(directory)
        target = folder / (uuid.uuid4().hex + "-" + name[:50])
        data = await self._bot.adapter.download(self._context["media"][index])

        def save():
            folder.mkdir(parents=True, exist_ok=True)
            with target.open("xb") as handle:
                handle.write(data)

        await asyncio.to_thread(save)
        return target

    def reply_stream(self):
        if not self._bot.capabilities.streaming:
            raise BridgeError("Streaming unavailable on this channel")
        return Stream(self)


class Stream:
    def __init__(self, message: Message):
        self.message = message
        self.content = ""
        self.closed = False
        self.id = uuid.uuid4().hex

    async def __aenter__(self):
        return self

    async def write(self, chunk: str):
        if self.closed:
            raise BridgeError("Stream closed")
        self.content += chunk
        await self.message._bot.adapter.stream(self.message._context, self.id, self.content, False)

    async def __aexit__(self, kind, *_):
        self.closed = True
        if not kind and self.content:
            await self.message._bot.adapter.stream(
                self.message._context, self.id, self.content, True
            )
            await self.message._bot.archive_outbound(
                self.message.chat.id, self.content, self.message._context["scope"]
            )


def identity(*values: str) -> str:
    return hashlib.sha256(json.dumps(values).encode()).hexdigest()


def incoming(
    bot: Bot,
    raw_id: str,
    chat: str,
    sender: str,
    text: str,
    files: list[dict],
    context: dict,
    kind: str = "",
    timestamp: float = 0,
) -> Message:
    if not (raw_id and sender and chat):
        raise BridgeError("Malformed incoming identifiers")
    if kind not in ("image", "video", "voice", "text", "file", "mixed"):
        kind = files[0]["type"] if files else ("text" if text else "unknown")
    msg = Message(
        id=identity(bot.scope, chat, raw_id),
        platform=bot.adapter.platform,
        bot_id=bot.name,
        chat=Chat(id=chat),
        sender=User(id=sender),
        text=text,
        type=kind,
        attachments=[Attachment.model_validate(f) for f in files],
        created_at=datetime.fromtimestamp(timestamp, UTC) if timestamp else datetime.now(UTC),
    )
    msg._context = {**context, "media": files, "scope": bot.scope}
    msg._bot = bot
    return msg
