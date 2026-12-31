# BotBridge

[![CI](https://github.com/AngGaGim/botbridge/actions/workflows/ci.yml/badge.svg)](https://github.com/AngGaGim/botbridge/actions/workflows/ci.yml)
![Python](https://img.shields.io/badge/Python-3.11%2B-3672a4)
[![License: MIT](https://img.shields.io/badge/license-MIT-16835b)](LICENSE)
[English](README_EN.md)

用同一段异步 Python 代码处理个人微信 iLink 和企业微信智能机器人的消息。可以直接嵌入现有应用，也可以运行独立的 FastAPI 网关，通过 HTTP 和签名 Webhook 对接其他语言的服务。

```python
from botbridge import Bot, Message
from botbridge.adapters import ILinkAdapter

bot = Bot(ILinkAdapter(name="personal"))


@bot.on_text()
async def echo(message: Message):
    await message.reply(message.text)


bot.run()
```

## 快速开始

需要 Python 3.11 或更新版本。首次安装会从 GitHub 下载固定版本的 OpeniLink。

```bash
git clone https://github.com/AngGaGim/botbridge.git
cd botbridge
uv sync --locked --all-extras
uv run botbridge echo --platform ilink
```

首次启动在终端扫码。用同一个名称和状态目录重启时会尝试恢复会话。只有向机器人发送消息的用户才会收到回复。测试时请使用自己的测试账号。

也可以在虚拟环境中直接安装 `pip install .`，按需选择 `pip install ".[server]"` 或 `pip install ".[server,redis]"`。请从本仓库安装，项目未发布到 PyPI。

**企业微信** 使用支持长连接的智能机器人凭据。向当前进程设置 `WECOM_BOT_ID` 和 `WECOM_SECRET`，再执行以下命令。

```bash
uv run botbridge echo --platform wecom
# 或试用流式回复
uv run python examples/wecom_echo.py
```

| 能力 | 微信 iLink | 企业微信智能机器人 |
| --- | --- | --- |
| 登录与接收 | 扫码登录、HTTP 长轮询、游标恢复 | Bot ID 与 Secret、WebSocket、心跳重连 |
| 文本、图片、文件 | 支持 | 支持 |
| 发起新消息 | 需要近期有效的会话上下文 | 按平台权限使用会话 ID |
| 流式回复 | 不支持 | `async with message.reply_stream()` |
| 消息下载 | `await message.download(directory)` | 同一接口，限制可信媒体域名 |

## 在应用内使用

```python
import os
from botbridge import BotManager, Message
from botbridge.adapters import ILinkAdapter, WeComAdapter

manager = BotManager()
manager.register("personal", ILinkAdapter())
manager.register("company", WeComAdapter(os.environ["WECOM_BOT_ID"], os.environ["WECOM_SECRET"]))


@manager.on_text()
async def handle(message: Message):
    if message.text == "/help":
        await message.reply("请发送要查询的问题。")


manager.run()
```

- `on_message()` 接收所有消息，`on_text()`、`on_image()`、`on_file()`、`on_voice()` 只接收指定类型。混合消息由 `on_message()` 或 `on("mixed")` 处理。
- `message.reply_file(path)` 与 `message.reply_image(path)` 使用原消息的回复上下文。`bot.send(chat_id, text)` 根据渠道能力发送。单个出站文件上限为 10 MiB，平台可能另有限制。
- `on_connected()`、`on_disconnected()` 接收 Bot，`on_error()` 接收异常。请在启动前注册异步处理器，阻塞任务请使用 `asyncio.to_thread`。
- 已有事件循环时使用 `await manager.start()`。启动是异步的，等待 `on_connected` 后再发送。退出时调用 `await manager.stop()` 和 `await manager.store.close()`。
- [双机器人示例](examples/multi_bot.py) · [本地模型问答](examples/ai_assistant.py) · [签名回调示例](examples/webhook_server.py)

## HTTP 网关

```bash
export BOTBRIDGE_API_KEY="$(python3 -c 'import secrets; print(secrets.token_urlsafe(32))')"
uv run botbridge serve --port 8000
```

或者设置同一环境变量后执行 `docker compose up -d --build`。Compose 默认只监听本机，使用独立卷保存状态。`.env.example` 供 Compose 参考，直接运行 CLI 时需导出相应的环境变量。

访问 [Swagger UI](http://127.0.0.1:8000/docs) 试用。`/health` 是进程探针，机器人是否在线请看 `GET /v1/bots`。所有 `/v1` 请求使用 Bearer 鉴权。以下命令在拥有相同环境变量的终端执行。

```bash
api=http://127.0.0.1:8000/v1
auth="Authorization: Bearer $BOTBRIDGE_API_KEY"
curl -fsS -H "$auth" -H 'Content-Type: application/json' \
  -d '{"id":"me","platform":"ilink"}' "$api/bots"
login=$(curl -fsS -H "$auth" -X POST "$api/bots/me/login" | \
  python3 -c 'import sys,json; print(json.load(sys.stdin)["login_id"])')
curl -fsS -H "$auth" "$api/logins/$login"
# phase 为 waiting 后获取扫码图，扫码后删除本地图片
curl -fsS -H "$auth" "$api/logins/$login/qr.svg" -o login.svg
```

| API | 用途 |
| --- | --- |
| `POST /v1/bots` | 注册，企微的 JSON 还需要 `bot_id` 和 `secret` |
| `GET /v1/bots/{id}`、`GET /v1/bots/{id}/capabilities` | 状态、渠道能力 |
| `POST /v1/bots/{id}/start`、`POST /v1/bots/{id}/stop` | 启动、停止 |
| `DELETE /v1/bots/{id}` | 移除注册，删除本地登录记录，不会在平台侧撤销授权 |
| `POST /v1/bots/{id}/messages` | 请求体 `{"chat_id":"...","text":"Hello"}` |
| `POST /v1/messages/{id}/reply` | 使用 Webhook 的 `data.id`，请求体 `{"text":"Hello"}` |
| `POST /v1/media?type=image` | multipart 字段 `file`，也可选 `type=file`。使用响应中的 `media_id` 代替文本发送 |

上传内容在内存保留 5 分钟，最多 100 项、合计 32 MiB。发送图片时提供 `{"type":"image","media_id":"..."}`，主动发送还需 `chat_id`。接口返回 `submitted` 表示已提交给平台，不代表用户已读。

### 签名 Webhook

配置 `BOTBRIDGE_WEBHOOK_URL` 和独立随机密钥 `BOTBRIDGE_WEBHOOK_SECRET`（至少 24 个字符）。仅允许 HTTPS 或本机 HTTP。网关发送 `bot.connected`、`bot.disconnected` 和 `message.received`。附件事件只含元数据，下载原件请使用 SDK。

```json
{
  "event": "message.received",
  "event_id": "opaque-event-id",
  "bot_id": "me",
  "platform": "ilink",
  "data": {
    "id": "opaque-event-id",
    "bot_id": "me",
    "platform": "ilink",
    "sender": {"id": "user"},
    "chat": {"id": "user"},
    "type": "text",
    "text": "你好",
    "attachments": [],
    "created_at": "2026-01-01T00:00:00Z"
  }
}
```

接收端使用原始请求体校验 `X-BotBridge-Signature`。其值为 `sha256=` 加 HMAC-SHA256 十六进制摘要，签名内容是 `X-BotBridge-Timestamp`、一个英文句点和原始字节。请校验时间窗口并按 `event_id` 去重。网络错误、429 和 5xx 最多尝试 3 次。参见 [FastAPI 接收示例](examples/webhook_server.py)。

## 运行边界

- 一个账号只运行一个监听实例。API 注册信息在进程内，重启后需重新注册。也可用 `BOTBRIDGE_ILINK_NAME`、`WECOM_BOT_ID` 和 `WECOM_SECRET` 在网关启动时注册。
- 默认 SQLite 文件 `.botbridge/state.sqlite3` 存放登录凭据、轮询游标和回复上下文，未额外加密。请限制目录权限，保护备份与二维码，公网部署需配置 TLS 和访问控制。可通过 `BOTBRIDGE_DB` 更换路径，或设置 `BOTBRIDGE_REDIS_URL` 启用 Redis。Redis 不提供多副本选主。
- 会话内有序处理，不同会话并发。消息接收时记录 24 小时去重标记，平台上下文可能更早失效。处理器异常或进程退出不会自动重放已标记的消息。重要任务请接入自己的持久化队列。发送结果不明时不自动重发。
- 网关鉴权密钥拥有整个实例的管理权限，请通过可信后端调用。Webhook 会发送消息内容，启用前请确认接收端可信。
- 本项目使用模拟平台数据测试。真实账号的权限、消息限制及文件格式需在目标环境验证。

## 开发

```bash
uv run ruff check
uv run ruff format --check
uv run pytest -q
```

设置 `TEST_REDIS_URL` 后运行 Redis 集成测试。测试无需真实微信账号。

[MIT](LICENSE) · 独立社区项目。协议客户端采用 [OpeniLink](https://github.com/openilink/openilink-sdk-python/tree/ccb3b46337acc0aad01d83329b4f298048ae1ac3) 和 [WeCom AI Bot SDK](https://github.com/WecomTeam/wecom-aibot-python-sdk)。上游依赖遵循各自的许可证。
