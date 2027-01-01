"""Opt-in SQLite transcript store. Never write platform credentials or signed media URLs."""

import asyncio
import json
import logging
import os
import time
import uuid
from collections import OrderedDict
from datetime import UTC, datetime
from pathlib import Path

import aiosqlite

from .models import MAX_BYTES, BridgeError, Media, identity

log = logging.getLogger("botbridge.history")


class History:
    def __init__(self, path: str | Path, days: int):
        if days < 1:
            raise ValueError("Retention must be positive")
        self.path = Path(path)
        self.days = days
        self.lock = asyncio.Lock()
        self.db = None
        self.next_sweep = 0
        self.files = OrderedDict()
        self.cached_bytes = 0

    async def open(self):
        self.path.parent.mkdir(mode=0o700, parents=True, exist_ok=True)
        os.close(os.open(self.path, os.O_CREAT | os.O_RDWR, 0o600))
        self.db = await aiosqlite.connect(self.path, isolation_level=None)
        self.db.row_factory = aiosqlite.Row
        await self.db.executescript("""
        PRAGMA secure_delete=ON;
        CREATE TABLE IF NOT EXISTS messages (
            seq INTEGER PRIMARY KEY AUTOINCREMENT, id TEXT UNIQUE NOT NULL,
            thread TEXT NOT NULL, bot TEXT NOT NULL, platform TEXT NOT NULL,
            chat TEXT NOT NULL, sender TEXT NOT NULL, outgoing INTEGER NOT NULL,
            kind TEXT NOT NULL, text TEXT NOT NULL, files TEXT NOT NULL,
            created TEXT NOT NULL, recorded REAL NOT NULL
        );
        CREATE INDEX IF NOT EXISTS messages_thread ON messages(thread, seq);
        CREATE INDEX IF NOT EXISTS messages_age ON messages(recorded);
        CREATE TABLE IF NOT EXISTS preferences (
            thread TEXT PRIMARY KEY, seen INTEGER DEFAULT 0, pinned INTEGER DEFAULT 0
        );
        """)
        await self.sweep()

    async def close(self):
        self.files.clear()
        self.cached_bytes = 0
        if self.db:
            await self.db.close()
            self.db = None
        self.next_sweep = 0

    @property
    def cutoff(self):
        return time.time() - 86400 * self.days

    async def sweep(self):
        now = time.time()
        if now >= self.next_sweep:
            await self.db.execute("DELETE FROM messages WHERE recorded < ?", (self.cutoff,))
            await self.db.execute(
                "DELETE FROM preferences WHERE NOT EXISTS (SELECT 1 FROM messages WHERE messages.thread=preferences.thread)"
            )
            self.next_sweep = now + 60
        while self.files and (
            len(self.files) > 512
            or self.cached_bytes > 32 * 1024**2
            or next(iter(self.files.values()))[0] <= now
        ):
            _, (_, size, _) = self.files.popitem(last=False)
            self.cached_bytes -= size

    async def record(self, bot, chat, content, *, inbound=None, scope=None):
        """Isolate optional storage failures from provider acknowledgements."""
        try:
            await self._append(bot, chat, content, inbound, scope or bot.scope)
        except Exception:
            log.exception("Could not archive a message for %s", bot.name)

    async def _append(self, bot, chat, content, inbound, scope):
        if inbound:
            mid = inbound.id
            sender = inbound.sender.id
            kind = inbound.type
            text = inbound.text
            created = inbound.created_at
            metadata = [f.model_dump() for f in inbound.attachments]
            refs = inbound._context.get("media", [])
        else:
            mid = uuid.uuid4().hex
            sender = bot.name
            created = datetime.now(UTC)
            if isinstance(content, Media):
                kind, text = content.type, ""
                metadata = [{"type": kind, "name": content.name, "size": len(content.data)}]
                refs = [content.data]
            else:
                kind, text, metadata, refs = "text", content, [], []
        async with self.lock:
            result = await self.db.execute(
                """INSERT OR IGNORE INTO messages
                (id,thread,bot,platform,chat,sender,outgoing,kind,text,files,created,recorded)
                VALUES (?,?,?,?,?,?,?,?,?,?,?,?)""",
                (
                    mid,
                    identity(scope, chat),
                    bot.name,
                    bot.adapter.platform,
                    chat,
                    sender,
                    int(inbound is None),
                    kind,
                    text,
                    json.dumps(metadata),
                    created.isoformat(),
                    time.time(),
                ),
            )
            if result.rowcount:
                for i, ref in enumerate(refs):
                    size = len(ref) if isinstance(ref, bytes) else len(json.dumps(ref))
                    self.files[(mid, i)] = (time.time() + 86400, size, ref)
                    self.cached_bytes += size
            await self.sweep()

    async def rows(self, sql, params=()):
        async with self.lock:
            await self.sweep()
            return [dict(r) for r in await self.db.execute_fetchall(sql, params)]

    async def conversations(self, offset, limit):
        return await self.rows(
            """
            WITH summary AS (
                SELECT m.thread,max(m.seq) AS latest,count(*) AS total,
                       sum(m.outgoing=0 AND m.seq>coalesce(p.seen,0)) AS unread,
                       coalesce(p.pinned,0) AS pinned
                FROM messages m LEFT JOIN preferences p ON m.thread=p.thread
                WHERE m.recorded>=? GROUP BY m.thread
            )
            SELECT s.*,m.bot,m.platform,m.chat,m.text,m.kind,m.created,m.files
            FROM summary s JOIN messages m ON m.seq=s.latest
            ORDER BY s.pinned DESC,s.latest DESC LIMIT ? OFFSET ?
        """,
            (self.cutoff, limit, offset),
        )

    async def messages(self, thread, before, limit, query):
        return await self.rows(
            """
            SELECT seq,id,thread,bot,platform,chat,sender,outgoing,kind,text,files,created
            FROM messages WHERE recorded>=? AND (? IS NULL OR thread=?)
                AND (? IS NULL OR seq<?) AND instr(lower(text),lower(?))>0
            ORDER BY seq DESC LIMIT ?
        """,
            (self.cutoff, thread, thread, before, before, query, limit),
        )

    async def preferences(self, thread, seen, pinned):
        async with self.lock:
            await self.db.execute(
                """
              INSERT INTO preferences(thread,seen,pinned)
              VALUES(?,coalesce(?,0),coalesce(?,0))
              ON CONFLICT(thread) DO UPDATE SET
              seen=max(seen,excluded.seen),pinned=coalesce(?,pinned)
            """,
                (thread, seen, pinned, pinned),
            )

    def describe(self, row, manager):
        files = json.loads(row.pop("files"))
        if "id" in row:
            for i, item in enumerate(files):
                item["available"] = (row["id"], i) in self.files
        row["attachments"] = files
        bot = manager.bots.get(row["bot"])
        row["writable"] = bool(
            bot and bot.status == "connected" and identity(bot.scope, row["chat"]) == row["thread"]
        )
        return row

    async def attachment(self, mid, index, manager):
        rows = await self.rows(
            "SELECT bot,chat,thread,files FROM messages WHERE id=? AND recorded>=?",
            (mid, self.cutoff),
        )
        entry = self.files.get((mid, index))
        if not rows or not entry:
            raise BridgeError("Attachment expired or unavailable")
        row = rows[0]
        item = json.loads(row["files"])[index]
        data = entry[2]
        if not isinstance(data, bytes):
            bot = manager.bots.get(row["bot"])
            if not bot or identity(bot.scope, row["chat"]) != row["thread"]:
                raise BridgeError("Reconnect the original account to retrieve this attachment")
            try:
                data = await bot.adapter.download(data)
            except Exception:
                raise BridgeError("Platform attachment unavailable") from None
        if len(data) > MAX_BYTES:
            raise BridgeError("Attachment too large")
        return item, data
