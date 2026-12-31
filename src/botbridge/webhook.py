"""Outbound signed events. Configure destinations locally, never via request data."""

import asyncio
import hashlib
import hmac
import json
import time
import uuid
from urllib.parse import urlsplit

import httpx

from .models import BridgeError


def signature(secret: str, timestamp: str, body: bytes) -> str:
    mac = hmac.new(secret.encode(), timestamp.encode() + b"." + body, hashlib.sha256)
    return "sha256=" + mac.hexdigest()


class Webhook:
    def __init__(self, url: str, secret: str):
        dest = urlsplit(url)
        local = dest.hostname in ("localhost", "127.0.0.1", "::1")
        if not dest.hostname or not (dest.scheme == "https" or (local and dest.scheme == "http")):
            raise ValueError("Webhook must use HTTPS or loopback HTTP")
        if len(secret) < 24:
            raise ValueError("Set a webhook secret of 24+ characters")
        self.url = url
        self.secret = secret

    async def post(self, event: str, bot_id: str, platform: str, data: dict, event_id: str = ""):
        body = json.dumps(
            {
                "event": event,
                "event_id": event_id or uuid.uuid4().hex,
                "bot_id": bot_id,
                "platform": platform,
                "data": data,
            },
            ensure_ascii=False,
            separators=(",", ":"),
        ).encode()
        async with httpx.AsyncClient(timeout=5, trust_env=False) as client:
            for attempt in range(3):
                stamp = str(int(time.time()))
                try:
                    res = await client.post(
                        self.url,
                        content=body,
                        headers={
                            "Content-Type": "application/json",
                            "X-BotBridge-Timestamp": stamp,
                            "X-BotBridge-Signature": signature(self.secret, stamp, body),
                        },
                    )
                    if res.is_success:
                        return
                    if res.status_code < 500 and res.status_code != 429:
                        break
                except httpx.TransportError:
                    pass
                if attempt < 2:
                    await asyncio.sleep(2**attempt)
        raise BridgeError("Webhook delivery failed")

    def bind(self, manager):
        @manager.on_message()
        async def forward(msg):
            await self.post(
                "message.received", msg.bot_id, msg.platform, msg.model_dump(mode="json"), msg.id
            )

        @manager.on_connected()
        async def connected(bot):
            await self.post("bot.connected", bot.name, bot.adapter.platform, {})

        @manager.on_disconnected()
        async def disconnected(bot):
            await self.post("bot.disconnected", bot.name, bot.adapter.platform, {})
