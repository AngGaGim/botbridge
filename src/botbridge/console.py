"""Console-facing routes share the gateway's authentication dependency."""

import os
from pathlib import Path
from typing import Annotated
from urllib.parse import quote

from fastapi import HTTPException, Query, Response
from fastapi.responses import RedirectResponse
from fastapi.staticfiles import StaticFiles
from pydantic import BaseModel, Field

from .history import History

Limit = Annotated[int, Query(ge=1, le=200)]
Positive = Annotated[int, Query(ge=1, le=2**63 - 1)]


class Preferences(BaseModel):
    seen: int | None = Field(None, ge=0, le=2**63 - 1)
    pinned: bool | None = None


def configured_history():
    days = int(os.getenv("BOTBRIDGE_HISTORY_DAYS", "0"))
    if days < 0:
        raise ValueError("BOTBRIDGE_HISTORY_DAYS must be non-negative")
    if not days:
        return None
    default = Path(os.getenv("BOTBRIDGE_DB", ".botbridge/state.sqlite3")).with_name(
        "history.sqlite3"
    )
    return History(os.getenv("BOTBRIDGE_HISTORY_DB") or default, days)


def mount_console(app):
    directory = Path(__file__).with_name("static")
    if not (directory / "index.html").is_file():
        return

    @app.get("/", include_in_schema=False)
    async def home():
        return RedirectResponse("/console/")

    app.mount("/console", StaticFiles(directory=directory, html=True), name="console")


def register_history(api, manager):
    def archive():
        if not manager.history:
            raise HTTPException(409, "History is disabled")
        return manager.history

    async def thread_info(thread):
        rows = await archive().messages(thread, None, 1, "")
        if not rows:
            raise HTTPException(404, "Unknown conversation")
        return archive().describe(rows[0], manager)

    @api.get("/console")
    async def metadata():
        return {
            "history_days": manager.history.days if manager.history else 0,
            "webhook": bool(os.getenv("BOTBRIDGE_WEBHOOK_URL")),
        }

    @api.get("/conversations")
    async def conversations(
        limit: Limit = 100, offset: Annotated[int, Query(ge=0, le=2**31 - 1)] = 0
    ):
        store = archive()
        return [store.describe(row, manager) for row in await store.conversations(offset, limit)]

    @api.get("/conversations/search")
    async def matching(q: Annotated[str, Query(min_length=1, max_length=256)]):
        store = archive()
        rows = await store.rows(
            "SELECT DISTINCT thread FROM messages WHERE recorded>=? AND instr(lower(text),lower(?))>0",
            (store.cutoff, q),
        )
        return [row["thread"] for row in rows]

    @api.get("/conversations/{thread}/messages")
    async def messages(
        thread: str,
        before: Positive | None = None,
        limit: Limit = 80,
        q: Annotated[str, Query(max_length=256)] = "",
    ):
        store = archive()
        return [
            store.describe(row, manager) for row in await store.messages(thread, before, limit, q)
        ]

    @api.get("/messages/search")
    async def search(
        q: Annotated[str, Query(min_length=1, max_length=256)],
        limit: Limit = 80,
        before: Positive | None = None,
    ):
        store = archive()
        return [
            store.describe(row, manager) for row in await store.messages(None, before, limit, q)
        ]

    @api.get("/attachments")
    async def attachments(limit: Limit = 100, before: Positive | None = None):
        store = archive()
        rows = await store.rows(
            """
            SELECT seq,id,thread,bot,platform,chat,sender,outgoing,kind,text,files,created
            FROM messages WHERE recorded>=? AND files!='[]' AND (? IS NULL OR seq<?)
            ORDER BY seq DESC LIMIT ?
        """,
            (store.cutoff, before, before, limit),
        )
        return [store.describe(row, manager) for row in rows]

    @api.get("/attachments/{mid}/{index}")
    async def attachment(mid: str, index: int):
        item, data = await archive().attachment(mid, index, manager)
        name = quote(item["name"] or "attachment", safe="")
        return Response(
            data,
            media_type="application/octet-stream",
            headers={
                "Content-Disposition": f"attachment; filename*=UTF-8''{name}",
                "X-Content-Type-Options": "nosniff",
            },
        )

    @api.patch("/conversations/{thread}")
    async def update(thread: str, body: Preferences):
        latest = await thread_info(thread)
        await archive().preferences(
            thread, min(body.seen, latest["seq"]) if body.seen is not None else None, body.pinned
        )
        return {"updated": True}

    return thread_info
