"""One ASGI worker owns the registered bot connections."""

import asyncio
import os
import secrets
import time
from contextlib import asynccontextmanager
from typing import Annotated, Literal

from fastapi import APIRouter, Depends, FastAPI, HTTPException, Request, UploadFile
from fastapi.exceptions import RequestValidationError
from fastapi.responses import JSONResponse, Response
from fastapi.security import HTTPAuthorizationCredentials, HTTPBearer
from pydantic import BaseModel, ConfigDict, Field, SecretStr

from . import BotManager, BridgeError, Media, RedisStore, SQLiteStore
from .adapters import ILinkAdapter, WeComAdapter
from .console import configured_history, mount_console, register_history
from .models import MAX_BYTES
from .webhook import Webhook


class Input(BaseModel):
    model_config = ConfigDict(extra="forbid", str_strip_whitespace=True)


class BotConfig(Input):
    id: str = Field(pattern=r"^[a-zA-Z0-9_-]{1,64}$")
    platform: Literal["ilink", "wecom"]
    bot_id: str = ""
    secret: SecretStr | None = None


class Outgoing(Input):
    type: Literal["text", "image", "file"] = "text"
    text: str = Field(default="", max_length=20000)
    media_id: str = ""


class Send(Outgoing):
    chat_id: str = Field(min_length=1, max_length=512)


def from_env():
    url = os.getenv("BOTBRIDGE_REDIS_URL")
    store = (
        RedisStore(url)
        if url
        else SQLiteStore(os.getenv("BOTBRIDGE_DB", ".botbridge/state.sqlite3"))
    )
    manager = BotManager(store=store)
    if name := os.getenv("BOTBRIDGE_ILINK_NAME"):
        manager.register(name, ILinkAdapter(show_qr=False))
    if bot_id := os.getenv("WECOM_BOT_ID"):
        manager.register("wecom", WeComAdapter(bot_id, os.environ["WECOM_SECRET"]))
    if webhook := os.getenv("BOTBRIDGE_WEBHOOK_URL"):
        Webhook(webhook, os.environ["BOTBRIDGE_WEBHOOK_SECRET"]).bind(manager)
    return manager


def create_app(manager: BotManager | None = None, *, api_key: str | None = None):
    manager = manager or from_env()
    manager.history = manager.history or configured_history()
    api_key = api_key or os.getenv("BOTBRIDGE_API_KEY", "")
    if len(api_key) < 24:
        raise ValueError("Set BOTBRIDGE_API_KEY to a random secret of 24+ characters")
    lock = asyncio.Lock()
    uploads: dict[str, tuple[float, Media]] = {}
    auth = HTTPBearer(auto_error=False)

    async def check(credentials: Annotated[HTTPAuthorizationCredentials | None, Depends(auth)]):
        if not credentials or not secrets.compare_digest(
            credentials.credentials.encode(), api_key.encode()
        ):
            raise HTTPException(401, "Unauthorized", headers={"WWW-Authenticate": "Bearer"})

    @asynccontextmanager
    async def lifespan(app):
        try:
            if manager.history:
                await manager.history.open()
            await manager.start()
            yield
        finally:
            await manager.stop()
            if manager.history:
                await manager.history.close()
            await manager.store.close()
            uploads.clear()

    app = FastAPI(title="BotBridge", version="0.1.0", lifespan=lifespan)
    api = APIRouter(prefix="/v1", dependencies=[Depends(check)])

    @app.exception_handler(RequestValidationError)
    async def invalid(request: Request, exc):
        return JSONResponse({"detail": "Invalid request. Check /docs for the schema."}, 422)

    @app.exception_handler(BridgeError)
    async def failed(request: Request, exc):
        return JSONResponse({"detail": str(exc)}, 409)

    @app.middleware("http")
    async def headers(request, call_next):
        if request.url.path == "/v1/media" and request.method == "POST":
            size = request.headers.get("content-length", "")
            if not size.isdecimal() or len(size) > 10 or int(size) > MAX_BYTES + 65536:
                return JSONResponse(
                    {"detail": "Expected Content-Length up to 10 MiB plus form overhead"}, 413
                )
        response = await call_next(request)
        response.headers["Cache-Control"] = "no-store"
        return response

    @app.get("/health")
    async def health():
        return {"status": "ok"}

    def find(bot_id):
        if bot_id not in manager.bots:
            raise HTTPException(404, "Unknown bot")
        return manager.bots[bot_id]

    def info(bot):
        result = {"id": bot.name, "platform": bot.adapter.platform, "status": bot.status}
        if isinstance(bot.adapter, ILinkAdapter):
            result["login_id"] = bot.adapter.login_id
        return result

    @api.get("/bots")
    async def bots():
        return [info(b) for b in manager.bots.values()]

    @api.post("/bots", status_code=201)
    async def register(config: BotConfig):
        async with lock:
            if config.id in manager.bots:
                raise HTTPException(409, "Duplicate bot")
            if config.platform == "wecom":
                if (
                    not config.bot_id
                    or not config.secret
                    or not config.secret.get_secret_value().strip()
                ):
                    raise HTTPException(422, "Missing WeCom credentials")
                adapter = WeComAdapter(config.bot_id, config.secret.get_secret_value())
            else:
                adapter = ILinkAdapter(show_qr=False)
            return info(manager.register(config.id, adapter))

    @api.get("/bots/{bot_id}")
    async def status(bot_id: str):
        return info(find(bot_id))

    @api.get("/bots/{bot_id}/capabilities")
    async def capabilities(bot_id: str):
        return find(bot_id).capabilities

    @api.post("/bots/{bot_id}/start")
    async def start(bot_id: str):
        async with lock:
            bot = find(bot_id)
            await bot.start()
            return info(bot)

    @api.post("/bots/{bot_id}/stop")
    async def stop(bot_id: str):
        async with lock:
            bot = find(bot_id)
            await bot.stop()
            return info(bot)

    @api.delete("/bots/{bot_id}")
    async def delete(bot_id: str):
        async with lock:
            bot = find(bot_id)
            await bot.stop()
            await manager.store.delete("login:" + bot_id)
            del manager.bots[bot_id]
            return {"deleted": bot_id}

    @api.post("/bots/{bot_id}/login")
    async def login(bot_id: str):
        async with lock:
            bot = find(bot_id)
            if not isinstance(bot.adapter, ILinkAdapter):
                raise HTTPException(409, "QR login is iLink only")
            await bot.start()
            return info(bot)

    @api.get("/logins/{login_id}")
    async def login_status(login_id: str):
        for bot in manager.bots.values():
            adapter = bot.adapter
            if isinstance(adapter, ILinkAdapter) and login_id == adapter.login_id:
                return {**info(bot), "phase": adapter.phase, "qr_content": adapter.qr}
        raise HTTPException(404, "Unknown login")

    def purge():
        for key, (expire, _) in list(uploads.items()):
            if expire <= time.monotonic():
                uploads.pop(key)

    @api.get("/logins/{login_id}/qr.svg", response_class=Response)
    async def qr_svg(login_id: str):
        from qrcode import make
        from qrcode.image.svg import SvgPathFillImage

        status = await login_status(login_id)
        if not status["qr_content"]:
            raise HTTPException(409, "QR code not available")
        qr = make(status["qr_content"], image_factory=SvgPathFillImage)
        return Response(qr.to_string(), media_type="image/svg+xml")

    @api.post("/media", status_code=201)
    async def upload(file: UploadFile, type: Literal["file", "image"] = "file"):
        data = await file.read(MAX_BYTES + 1)
        if not 0 < len(data) <= MAX_BYTES:
            raise HTTPException(413, "Empty or oversized file")
        purge()
        if (
            len(uploads) >= 100
            or sum(len(m.data) for _, m in uploads.values()) + len(data) > 32 * 1024**2
        ):
            raise HTTPException(429, "Upload cache full")
        key = secrets.token_hex(16)
        name = (file.filename or "upload").replace(chr(92), "/").split("/")[-1][:150]
        uploads[key] = (time.monotonic() + 300, Media(name=name, type=type, data=data))
        return {"media_id": key, "expires_in": 300}

    def content(body):
        if body.type == "text":
            if not body.text or body.media_id:
                raise HTTPException(422, "Expected text only")
            return body.text
        purge()
        saved = uploads.get(body.media_id)
        if not saved or saved[1].type != body.type or body.text:
            raise HTTPException(422, "Provide matching media_id")
        return saved[1]

    @api.post("/bots/{bot_id}/messages")
    async def send(bot_id: str, body: Send):
        await find(bot_id).send(body.chat_id, content(body))
        return {"status": "submitted"}

    @api.post("/messages/{message_id}/reply")
    async def reply(message_id: str, body: Outgoing):
        await manager.reply(message_id, content(body))
        return {"status": "submitted"}

    thread_info = register_history(api, manager)

    @api.post("/conversations/{thread}/messages")
    async def send_in_thread(thread: str, body: Outgoing):
        latest = await thread_info(thread)
        if not latest["writable"]:
            raise BridgeError("Reconnect the original bot account")
        await find(latest["bot"]).send(latest["chat"], content(body))
        return {"status": "submitted"}

    app.include_router(api)
    mount_console(app)
    return app
