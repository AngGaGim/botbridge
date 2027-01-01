# BotBridge

[简体中文](README.md) · [Examples](examples) · [MIT](LICENSE)

Build one async Python handler for Weixin iLink and WeCom intelligent bots. Run it in your application, or use the FastAPI gateway with signed outgoing webhooks.

## Local development quick start

Use Python 3.11+ and [uv](https://docs.astral.sh/uv/). The Vue console also requires Node.js 22.12+ and npm. For API-only development, skip the npm commands and use [Swagger UI](http://127.0.0.1:8000/docs). The gateway starts with SQLite and no bot accounts.

### 1. Install dependencies

Run these commands on macOS or Linux. Skip the first two lines if you already have the repository open. The initial install downloads a pinned OpeniLink archive from GitHub.

```bash
git clone https://github.com/AngGaGim/botbridge.git
cd botbridge
uv sync --locked --extra server
npm --prefix frontend ci
```

### 2. Configure the gateway

Run these commands from the repository root. They preserve any existing `.env` file.

```bash
test -e .env || cp .env.example .env
chmod 600 .env
uv run --locked --extra server python -c 'import secrets; print(secrets.token_urlsafe(32))'
```

Paste the generated value after `BOTBRIDGE_API_KEY=` in `.env`, or keep an existing random key of at least 24 characters. Keep it out of Git, frontend files and `VITE_*` variables. Leave the channel, webhook and Redis settings blank for a local test.

To see new conversations in the console, change `BOTBRIDGE_HISTORY_DAYS=0` to `BOTBRIDGE_HISTORY_DAYS=30`. This stores new messages in plaintext locally for 30 days. It does not import earlier platform history.

### 3. Run both services

For day-to-day development, start here. Open two terminals at the repository root. Press `Ctrl+C` in each terminal to stop its process.

**Terminal A · FastAPI**

```bash
uv run --locked --extra server --env-file .env botbridge serve
```

Check that [the health endpoint](http://127.0.0.1:8000/health) returns `{"status":"ok"}`. In [Swagger UI](http://127.0.0.1:8000/docs), click **Authorize**, paste just the key and run `GET /v1/bots`. An empty gateway returns `[]`.

**Terminal B · Vue**

```bash
npm --prefix frontend run dev
```

Open the [development console](http://127.0.0.1:5173/console/), click **连接网关** in the lower left and enter the same key. This replaces demo data with live data. Reconnect after refreshing the page. Vite updates the frontend as you edit and proxies API calls to `127.0.0.1:8000`.

### 4. Connect a test bot (optional)

Select **机器人管理 → 添加机器人**, enter a name such as `my_bot` and choose a channel. Use a test account with only one listener.

- **iLink** — Click **注册机器人**, then **扫码登录** and confirm the QR login in Weixin.
- **WeCom** — Enter the Bot ID and Secret for a WebSocket-enabled bot, click **注册机器人**, then **启动**.

Send the bot a test message. With history enabled, open **会话记录** to verify receipt and try a reply. For automatic replies, see the [SDK example](#sdk-quick-start).

### Reloading and troubleshooting

For Python auto-reload, stop terminal A's server and run the following command instead. Each reload restarts the gateway. Re-register manually added bots after any restart, or [configure them at startup](#operational-limits).

```bash
uv run --locked --extra server --env-file .env uvicorn botbridge.server:create_app --factory --reload --reload-dir src
```

- **Missing key or 401** — Include `--env-file .env`. Exported variables take precedence. Run `unset BOTBRIDGE_API_KEY` to clear a stale shell value. Restart manually after editing `.env` and reconnect.
- **Connection failure** — Check [FastAPI](http://127.0.0.1:8000/health), then [the Vite proxy](http://127.0.0.1:5173/health). Use the port printed by Vite if 5173 is taken.
- **404 on port 8000 at /console/** — Use the Vite URL for development or [build the console](#web-console) before starting FastAPI.

## SDK quick start

To try automatic replies from the repository root, stop any gateway listening on the same account first.

```bash
uv run --locked botbridge echo --platform ilink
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

## Web console

Build with Node 22.12+ using `npm --prefix frontend ci` and `npm --prefix frontend run build` from the repository root before starting or packaging the gateway. Docker builds it automatically. Open [the console](http://127.0.0.1:8000/console/) and select **连接网关** to leave the local demo and enter your gateway key. The key is kept in page memory. Use a trusted HTTPS origin or loopback only.

Transcript storage is off by default. Set `BOTBRIDGE_HISTORY_DAYS=30` before starting the gateway to retain new messages for 30 days. This does not backfill older platform messages. Plaintext transcripts and attachment metadata are kept in SQLite next to the state database, or at `BOTBRIDGE_HISTORY_DB`. Disabling history does not erase existing files. Protect the directory and backups. Cached attachments and download references expire after at most 24 hours or on restart. The key permits reading all conversations and sending real messages.

## REST gateway

If the gateway is already running, skip the startup commands below. To run it with a temporary key in the process environment, use the following commands.

```bash
export BOTBRIDGE_API_KEY="$(python3 -c 'import secrets; print(secrets.token_urlsafe(32))')"
uv run --locked --extra server botbridge serve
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
