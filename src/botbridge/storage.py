"""Private state for a single gateway owner. Values are JSON objects."""

import asyncio
import json
import os
import time
from pathlib import Path
from typing import Protocol

import aiosqlite


class Store(Protocol):
    async def get(self, key: str) -> dict | None: ...
    async def put(self, key: str, value: dict, ttl: int = 0) -> None: ...
    async def delete(self, key: str) -> None: ...
    async def close(self) -> None: ...


class MemoryStore:
    def __init__(self):
        self.data: dict[str, tuple[float, dict]] = {}
        self.sweep = 0.0

    async def get(self, key):
        if key in self.data:
            expires, value = self.data[key]
            if expires > time.time():
                return value
            del self.data[key]

    async def put(self, key, value, ttl=0):
        now = time.time()
        if now >= self.sweep:
            self.data = {k: v for k, v in self.data.items() if v[0] > now}
            self.sweep = now + 60
        self.data[key] = (now + ttl if ttl else float("inf"), value)

    async def delete(self, key):
        self.data.pop(key, None)

    async def close(self):
        pass


class SQLiteStore:
    def __init__(self, path: str | Path = ".botbridge/state.sqlite3"):
        self.path = Path(path)
        self.db = None
        self.lock = asyncio.Lock()
        self.sweep = 0.0

    async def _db(self):
        async with self.lock:
            if self.db is None:
                self.path.parent.mkdir(mode=0o700, parents=True, exist_ok=True)
                fd = os.open(self.path, os.O_CREAT | os.O_RDWR, 0o600)
                os.close(fd)
                db = await aiosqlite.connect(self.path, isolation_level=None)
                try:
                    await db.execute(
                        "CREATE TABLE IF NOT EXISTS state (k TEXT PRIMARY KEY,v TEXT NOT NULL,expires REAL)"
                    )
                    await db.execute("CREATE INDEX IF NOT EXISTS expiry ON state(expires)")
                except BaseException:
                    await db.close()
                    raise
                self.db = db
            return self.db

    async def get(self, key):
        db = await self._db()
        rows = await db.execute_fetchall(
            "SELECT v FROM state WHERE k=? AND (expires IS NULL OR expires>?)", (key, time.time())
        )
        return json.loads(rows[0][0]) if rows else None

    async def put(self, key, value, ttl=0):
        db = await self._db()
        now = time.time()
        if now >= self.sweep:
            self.sweep = now + 60
            await db.execute("DELETE FROM state WHERE expires<=?", (now,))
        await db.execute(
            "INSERT OR REPLACE INTO state VALUES (?,?,?)",
            (key, json.dumps(value), now + ttl if ttl else None),
        )

    async def delete(self, key):
        db = await self._db()
        await db.execute("DELETE FROM state WHERE k=?", (key,))

    async def close(self):
        if self.db is not None:
            await self.db.close()
            self.db = None


class RedisStore:
    def __init__(self, url: str, prefix: str = "botbridge:"):
        from redis.asyncio import Redis

        self.client = Redis.from_url(url)
        self.prefix = prefix

    async def get(self, key):
        raw = await self.client.get(self.prefix + key)
        return json.loads(raw) if raw else None

    async def put(self, key, value, ttl=0):
        await self.client.set(self.prefix + key, json.dumps(value), ex=ttl or None)

    async def delete(self, key):
        await self.client.delete(self.prefix + key)

    async def close(self):
        await self.client.aclose()
