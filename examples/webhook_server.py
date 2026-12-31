"""Run locally with uv run uvicorn examples.webhook_server:app --port 9000."""

import hmac
import json
import os
import time

import httpx
from fastapi import FastAPI, HTTPException, Request

from botbridge.webhook import signature

app = FastAPI()
seen: dict[str, float] = {}


@app.post("/events")
async def receive(request: Request):
    body = await request.body()
    stamp = request.headers.get("X-BotBridge-Timestamp", "")
    expected = signature(os.environ["BOTBRIDGE_WEBHOOK_SECRET"], stamp, body)
    if (
        len(stamp) > 12
        or not stamp.isascii()
        or not stamp.isdigit()
        or abs(time.time() - int(stamp)) > 300
        or not hmac.compare_digest(
            expected.encode(), request.headers.get("X-BotBridge-Signature", "").encode()
        )
    ):
        raise HTTPException(401)
    event = json.loads(body)
    now = time.time()
    for key, until in list(seen.items()):
        if until < now:
            del seen[key]
    if event["event_id"] in seen:
        return {"duplicate": True}
    # A production receiver should persist the event before acknowledging it.
    seen[event["event_id"]] = now + 600
    if event["event"] == "message.received" and event["data"]["type"] == "text":
        async with httpx.AsyncClient(timeout=4, trust_env=False) as client:
            response = await client.post(
                "http://127.0.0.1:8000/v1/messages/" + event["data"]["id"] + "/reply",
                headers={"Authorization": "Bearer " + os.environ["BOTBRIDGE_API_KEY"]},
                json={"text": "Received!"},
            )
            response.raise_for_status()
    return {"ok": True}
