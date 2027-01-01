# BotBridge 控制台

Vue 3、TypeScript 和 Vite 项目。入口为 `/console/`。示例和真实网关共用界面，切换时销毁前一个工作空间的草稿、附件和网络请求。

## 开发

使用 Node.js 22.12+ 和 npm。在本目录执行以下命令。

```sh
npm ci
npm run dev
```

打开 http://127.0.0.1:5173/console/ 。默认显示本地样例，支持筛选、搜索、模拟回复、导出和附件预览。演示操作不会调用微信接口。

开发服务器将 `/v1`、`/health`、`/docs` 及 `/openapi.json` 代理到本机 8000 端口。按照[本地开发快速启动](../README.md#本地开发快速启动)配置密钥并启动后端后，从左下角选择「连接网关」，使用网关的 API Key 登录。切勿将 API Key 放入前端配置、VITE_ 环境变量、URL 或代码。

## 生产构建

```sh
npm run check
npm run build
```

构建结果输出至 `../src/botbridge/static/`。在构建之后运行 `uv build --wheel` 或安装 Python 包，生成的控制台资源会一同打包。仅安装 SDK 时可以跳过前端构建。Docker Compose 自动完成前后端构建。

## 功能范围

- 运行概览与机器人管理。个人微信使用扫码登录，企业微信使用 Bot ID 和 Secret。网关手动注册信息随进程结束清除。
- 会话按原机器人账户和聊天 ID 隔离，按接收顺序展示。平台未提供联系人昵称时显示会话 ID。未读与置顶状态由同一个网关的管理员共享。
- 网关开启历史存储后，支持分页、跨会话搜索、导出文本、附件查看及发送。界面定期刷新，发送成功表示平台提交成功，无法证明用户已读。
- 媒体页只在用户请求时获取平台附件。网关重启、缓存过期或平台限制均可能导致附件无法下载。
- Webhook 页显示配置状态和格式示例。API 页提供请求示例，真实调试使用 Swagger UI。

## 代码结构

| 文件 | 职责 |
| --- | --- |
| `src/App.vue`、`src/Console.vue` | 当前页面身份、连接切换、导航 |
| `src/workspace.ts`、`src/api.ts` | 网关鉴权、数据刷新与会话操作 |
| `src/components/Inbox.vue`、`Attachment.vue` | 历史、回复与附件 |
| `src/components/Pages.vue` | 概览、机器人管理、媒体和开发工具 |
| `src/demo.ts`、`public/` | 虚构数据和原型中的插图 |
