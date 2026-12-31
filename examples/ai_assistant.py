"""Opt-in local chat service using an OpenAI-compatible endpoint."""

import os

import httpx

from botbridge import Bot, Message
from botbridge.adapters import ILinkAdapter

bot = Bot(ILinkAdapter(name="assistant"))


@bot.on_text()
async def ask(message: Message):
    async with httpx.AsyncClient(timeout=45, trust_env=False) as client:
        result = await client.post(
            "http://127.0.0.1:11434/v1/chat/completions",
            json={
                "model": os.environ["LOCAL_MODEL"],
                "messages": [{"role": "user", "content": message.text}],
            },
        )
        result.raise_for_status()
        await message.reply(result.json()["choices"][0]["message"]["content"])


if __name__ == "__main__":
    bot.run()
