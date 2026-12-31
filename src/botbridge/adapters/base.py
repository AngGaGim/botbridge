from __future__ import annotations

from abc import ABC, abstractmethod
from typing import TYPE_CHECKING

from ..models import BridgeError, Capabilities, Media

if TYPE_CHECKING:
    from ..runtime import Bot


class Adapter(ABC):
    platform: str
    account: str = ""
    name: str = ""
    capabilities = Capabilities()

    @abstractmethod
    async def run(self, bot: Bot) -> None:
        """Listen until cancelled; call bot.ready() after authentication."""

    @abstractmethod
    async def send(self, chat: str, content: str | Media, context: dict) -> None: ...

    async def stream(self, context: dict, stream_id: str, content: str, finish: bool):
        raise BridgeError("Streaming not supported")

    async def download(self, file: dict) -> bytes:
        raise BridgeError("Download not supported")
