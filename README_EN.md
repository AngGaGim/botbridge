# BotBridge

[简体中文](README.md) · [Examples](examples) · [MIT](LICENSE)

Build one async Python handler for Weixin iLink and WeCom intelligent bots. Run it in your application, or use the FastAPI gateway with signed outgoing webhooks.

## Install

Use Python 3.11+. Install from this repository. The media-capable OpeniLink dependency is pinned to a GitHub archive and its SHA-256 digest.

```bash
git clone https://github.com/AngGaGim/botbridge.git
cd botbridge
uv sync --locked --all-extras
uv run botbridge echo --platform ilink
```

Scan the terminal QR code to start. Alternatively, export `WECOM_BOT_ID` and `WECOM_SECRET` for a WebSocket-enabled bot and run `uv run botbridge echo --platform wecom`. Use a test account. The examples respond to real incoming messages when connected.

Without uv, run `pip install .` for the SDK or `pip install ".[server,redis]"` for the gateway in a virtual environment.

## Python

```python
from botbridge import Bot, Message
from botbridge.adapters import ILinkAdapter

bot = Bot(ILinkAdapter(name="personal"))


@bot.on_text()
async def echo(message: Message):
    await message.reply(message.text)


bot.run()
```

Use `WeComAdapter(bot_id, secret)` for WeCom. Register multiple named adapters with [BotManager](examples/multi_bot.py). Use `on_message()` for all message types including mixed messages. Both adapters support image and file replies, attachment downloads and text. WeCom also supports [streaming replies](examples/wecom_echo.py). New iLink messages require recent inbound context.

For an existing event loop, use `await manager.start()`, observe `on_connected()` before sending, then call `await manager.stop()` and `await manager.store.close()` at shutdown.

## REST gateway

```bash
export BOTBRIDGE_API_KEY="$(python3 -c 'import secrets; print(secrets.token_urlsafe(32))')"
uv run botbridge serve
```

Or run `docker compose up -d --build` with the same variable. Visit [Swagger UI](http://127.0.0.1:8000/docs). Supply the key through the Authorize dialog. All `/v1` routes require Bearer authentication.

1. Register with `POST /v1/bots` using `{"platform":"ilink","id":"me"}`. For WeCom, set platform to `wecom` and supply `bot_id` and `secret`.
2. Use `POST /v1/bots/me/login` for iLink. Poll `GET /v1/logins/{login_id}` and fetch the authenticated `/v1/logins/{login_id}/qr.svg` while waiting. For WeCom, use `POST /v1/bots/{id}/start`.
3. Check `GET /v1/bots`. Send `{"text":"Hello"}` to `POST /v1/messages/{id}/reply` with the incoming webhook's `data.id`. To start a conversation where supported, add `chat_id` and use `POST /v1/bots/{id}/messages`.
4. Upload files via `POST /v1/media?type=file` with multipart field `file`. Send `{"type":"file","media_id":"..."}` instead of text. Use `image` in both requests for images. Uploads expire after five minutes, with limits of 10 MiB each and 32 MiB in total.

Set `BOTBRIDGE_WEBHOOK_URL` and an independent random `BOTBRIDGE_WEBHOOK_SECRET` of at least 24 characters to receive `message.received`, `bot.connected` and `bot.disconnected`. Verify the timestamp, compute HMAC-SHA256 over the timestamp followed by a period and the unchanged request bytes, and deduplicate by `event_id`. See [the receiver](examples/webhook_server.py). Transport errors, 429 and 5xx responses are retried up to three attempts total. Attachment events carry metadata only. Use the SDK to download files.

## Operational limits

- Single process, one owner per account. API registrations live in memory. Re-register after restart or use the environment variables in [.env.example](.env.example). The CLI reads process variables. Compose also reads `.env`.
- SQLite state includes sensitive session data in plaintext. Protect `.botbridge/`, backups and QR codes. Set `BOTBRIDGE_DB` to relocate the file, or `BOTBRIDGE_REDIS_URL` for Redis storage. Redis does not coordinate multiple listeners.
- Messages are ordered per chat. Deduplication markers and reply handles expire after 24 hours. Platform permissions may expire earlier. A crash or handler failure after admission may lose work. Use a durable application queue for critical tasks. Ambiguous send outcomes are not retried.
- The API key controls the entire gateway. Keep the service private, use TLS and send webhooks only to a trusted destination. The integration tests use simulated provider traffic. Validate live platform permissions and file support before production use.

Run `uv run pytest -q`, `uv run ruff check` and `uv run ruff format --check`. Set `TEST_REDIS_URL` to include the Redis test.

Independent project using [OpeniLink](https://github.com/openilink/openilink-sdk-python) and the [WeCom AI Bot SDK](https://github.com/WecomTeam/wecom-aibot-python-sdk). Dependencies retain their respective licenses.
