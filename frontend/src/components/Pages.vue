<script setup lang="ts">
import { computed, onUnmounted, ref, watch } from "vue";
import {
  type Bot,
  type Message,
  type Platform,
  asset,
  platforms,
  navs,
  day,
  clock,
  preview,
} from "../types";
import type { Workspace } from "../workspace";
import Icon from "./Icon.vue";
import Avatar from "./Avatar.vue";
import Attachment from "./Attachment.vue";
import DialogBox from "./DialogBox.vue";
const { ws } = defineProps<{ ws: Workspace }>();
defineEmits(["connect"]);
const running = computed(
  () => ws.bots.filter((b) => b.status === "connected").length,
);
const stats = computed(() => [
  ["运行中的机器人", running.value + " / " + ws.bots.length],
  ["会话总数", ws.chats.length],
  ["未读消息", ws.unread],
]);
const stateLabels: Record<string, string> = {
  connected: "运行中",
  starting: "启动中",
  login_required: "等待登录",
  reconnecting: "重连中",
  stopped: "已停止",
};
const modal = ref(""),
  activeBot = ref<Bot>(),
  busy = ref(false),
  error = ref(""),
  id = ref(""),
  platform = ref<Platform>("ilink"),
  botId = ref(""),
  secret = ref(""),
  phase = ref(""),
  qr = ref("");
let timer: number,
  epoch = 0;
function clearQr() {
  epoch++;
  window.clearTimeout(timer);
  if (qr.value) URL.revokeObjectURL(qr.value);
  qr.value = "";
  phase.value = "";
}
function dismiss() {
  clearQr();
  modal.value = "";
  error.value = "";
  secret.value = "";
  botId.value = "";
  id.value = "";
}
onUnmounted(clearQr);
function act(b: Bot, action: string) {
  activeBot.value = b;
  modal.value = action;
  error.value = "";
}
async function register() {
  if (busy.value) return;
  if (
    ws.bots.some((b) => b.id === id.value.trim() || b.name === id.value.trim())
  ) {
    error.value = "名称已存在";
    return;
  }
  busy.value = true;
  error.value = "";
  try {
    if (ws.demo)
      ws.bots.push({
        id: "example" + ws.bots.length,
        name: id.value.trim(),
        platform: platform.value,
        status: "stopped",
      });
    else {
      await ws.api.post("bots", {
        id: id.value.trim(),
        platform: platform.value,
        ...(platform.value === "wecom"
          ? { bot_id: botId.value, secret: secret.value }
          : {}),
      });
      await ws.refresh();
    }
    dismiss();
    ws.toast("已注册，请启动机器人");
  } catch (e) {
    error.value = (e as Error).message;
  } finally {
    busy.value = false;
  }
}
async function change(b: Bot, action: string) {
  if (busy.value) return;
  busy.value = true;
  error.value = "";
  try {
    if (ws.demo) {
      if (action === "remove") ws.bots = ws.bots.filter((x) => x.id !== b.id);
      else b.status = action === "stop" ? "stopped" : "connected";
      for (const c of ws.chats)
        if (c.bot === b.id) c.writable = action === "start";
    } else {
      const path = "bots/" + encodeURIComponent(b.id);
      if (action === "remove") await ws.api.post(path, undefined, "DELETE");
      else await ws.api.post(path + "/" + action);
      await ws.refresh();
    }
    dismiss();
  } catch (e) {
    if (modal.value) error.value = (e as Error).message;
    else ws.toast(e);
  } finally {
    busy.value = false;
  }
}
async function login(b: Bot) {
  clearQr();
  act(b, "qr");
  const serial = epoch;
  phase.value = "正在申请二维码…";
  try {
    const reply = await ws.api.post(
      "bots/" + encodeURIComponent(b.id) + "/login",
    );
    const path = "logins/" + reply.login_id;
    let previous = "";
    async function poll() {
      if (epoch !== serial) return;
      try {
        const status = await ws.api.get<{
          phase: string;
          qr_content: string | null;
          status: string;
        }>(path);
        if (epoch !== serial) return;
        if (status.status === "connected") {
          dismiss();
          ws.toast("已连接");
          await ws.refresh();
          return;
        }
        if (status.phase === "expired" || status.status === "stopped") {
          clearQr();
          phase.value = "二维码已过期或已停止，请关闭后重试。";
          return;
        }
        if (status.qr_content && status.qr_content !== previous) {
          const blob = await ws.api.file(path + "/qr.svg");
          if (epoch !== serial) return;
          if (qr.value) URL.revokeObjectURL(qr.value);
          qr.value = URL.createObjectURL(blob);
          previous = status.qr_content;
        }
        phase.value =
          status.phase === "scanned"
            ? "请在微信中确认登录"
            : qr.value
              ? "使用微信扫码登录，请勿转发二维码"
              : "正在等待平台返回二维码…";
        timer = window.setTimeout(poll, 1800);
      } catch (e) {
        if (epoch === serial) error.value = (e as Error).message;
      }
    }
    await poll();
  } catch (e) {
    if (serial === epoch) error.value = (e as Error).message;
  }
}
const files = ref<Message[]>([]),
  more = ref(false);
let mediaTicket = 0;
async function loadFiles(append = false) {
  const ticket = ++mediaTicket;
  if (ws.demo) {
    files.value = Object.values(ws.history)
      .flat()
      .filter((m) => m.attachments.length);
    return;
  }
  if (!ws.status.history_days) return;
  try {
    const limit = 100;
    const part = await ws.api.get<Message[]>(
      "attachments?limit=" +
        limit +
        (append ? "&before=" + files.value.at(-1)?.seq : ""),
    );
    if (ticket !== mediaTicket) return;
    more.value = part.length === limit;
    files.value = append ? files.value.concat(part) : part;
  } catch (e) {
    ws.toast(e);
  }
}
watch(
  () => [ws.page, ws.loaded],
  () => {
    dismiss();
    if (ws.page === 3) void loadFiles();
  },
  { immediate: true },
);
const hooks = ["message.received", "bot.connected", "bot.disconnected"];
const event = ref(0);
const snippet = computed(() =>
  JSON.stringify(
    {
      event: hooks[event.value],
      event_id: "demo_event",
      bot_id: "personal",
      platform: "ilink",
      data: event.value
        ? {}
        : {
            id: "demo_message",
            type: "text",
            text: "你好",
            sender: { id: "demo_user" },
            chat: { id: "demo_chat" },
            attachments: [],
          },
    },
    null,
    2,
  ),
);
const api = [
  ["GET", "/health", "健康检查"],
  ["GET", "/v1/bots", "机器人列表"],
  ["POST", "/v1/bots", "注册机器人", '{"id":"personal","platform":"ilink"}'],
  ["POST", "/v1/bots/{id}/login", "扫码登录"],
  ["GET", "/v1/logins/{login_id}/qr.svg", "获取二维码"],
  ["GET", "/v1/conversations", "会话列表"],
  ["GET", "/v1/conversations/{thread}/messages", "会话历史"],
  [
    "POST",
    "/v1/conversations/{thread}/messages",
    "发送会话消息",
    '{"text":"你好"}',
  ],
  [
    "POST",
    "/v1/bots/{id}/messages",
    "主动发送",
    '{"chat_id":"demo_chat","text":"你好"}',
  ],
  ["POST", "/v1/messages/{id}/reply", "回复消息", '{"text":"你好"}'],
  ["POST", "/v1/media", "上传附件", "multipart/form-data · file"],
];
const endpoint = ref(api[0]);
</script>
<template>
  <section class="page">
    <div class="row">
      <button class="icon mobile" aria-label="导航" @click="ws.navOpen = true">
        <Icon name="menu" />
      </button>
      <h1 class="grow">{{ navs[ws.page][1] }}</h1>
      <button v-if="ws.page === 1" class="btn yellow" @click="modal = 'add'">
        <Icon name="plus" />添加机器人
      </button>
      <button v-else-if="ws.page === 3" class="btn" @click="loadFiles()">
        刷新
      </button>
      <button v-else-if="ws.demo" class="btn" @click="$emit('connect')">
        连接网关
      </button>
      <a
        v-else-if="ws.page === 5"
        class="btn"
        href="/docs"
        target="_blank"
        rel="noopener"
        >Swagger UI</a
      >
    </div>
    <template v-if="ws.page === 0">
      <p class="lead">
        {{
          ws.demo
            ? "本地演示工作空间 · 统计仅涵盖当前样例"
            : "连接到本机网关 · " +
              (ws.status.history_days
                ? "记录保留 " + ws.status.history_days + " 天"
                : "会话存储未开启")
        }}
      </p>
      <div class="cards">
        <button
          class="card"
          v-for="([label, value], i) in stats"
          :key="label"
          @click="
            ws.navigate(i ? 2 : 1);
            ws.tab = i === 2 ? 1 : 0;
          "
        >
          {{ label }}<strong>{{ value }}</strong>
        </button>
      </div>
      <h2>最近会话</h2>
      <div class="table">
        <button
          v-for="c in [...ws.chats]
            .sort((a, b) => b.latest - a.latest)
            .slice(0, 5)"
          :key="c.thread"
          class="row tr"
          @click="ws.choose(c)"
        >
          <Avatar :chat="c" badge />
          <div class="grow">
            <b class="ellipsis">{{ c.chat }}</b>
            <p class="ellipsis sub">{{ preview(c) }}</p>
          </div>
          <span class="sub">{{ day(c.created) }} {{ clock(c.created) }}</span>
        </button>
        <p v-if="!ws.chats.length" class="empty">暂无会话记录</p>
      </div>
    </template>
    <template v-else-if="ws.page === 1">
      <p class="lead">
        管理个人微信与企业微信的连接。{{
          ws.demo
            ? "此处操作只影响本页示例。"
            : "手动注册的机器人重启后需重新注册，自动启动请使用环境变量。"
        }}
      </p>
      <div class="cards">
        <div class="card" v-for="b in ws.bots" :key="b.id">
          <div class="row">
            <img class="platform" :src="asset(b.platform + '.svg')" alt="" />
            <h3 class="grow ellipsis">{{ ws.botName(b.id) }}</h3>
            <span class="pill" :class="{ green: b.status === 'connected' }">{{
              stateLabels[b.status] || b.status
            }}</span>
          </div>
          <p>
            {{ platforms[b.platform] }} ·
            {{ b.platform === "wecom" ? "WebSocket" : "HTTP 长轮询" }}
          </p>
          <div class="row between tr">
            <span class="sub">认证方式</span
            >{{ b.platform === "wecom" ? "Bot ID + Secret" : "扫码登录" }}
          </div>
          <div class="row between tr">
            <span class="sub">流式回复</span
            >{{ b.platform === "wecom" ? "支持" : "不支持" }}
          </div>
          <div class="row between tr">
            <span class="sub">可发消息</span>文本、图片、文件
          </div>
          <div class="row wrap">
            <button
              v-if="
                !ws.demo && b.platform === 'ilink' && b.status !== 'connected'
              "
              class="btn yellow"
              @click="login(b)"
            >
              扫码登录
            </button>
            <button
              v-if="
                b.status === 'stopped' && (ws.demo || b.platform === 'wecom')
              "
              class="btn"
              :disabled="busy"
              @click="change(b, 'start')"
            >
              启动
            </button>
            <button
              v-if="b.status !== 'stopped'"
              class="btn"
              @click="act(b, 'stop')"
            >
              停止
            </button>
            <button
              class="btn"
              @click="
                ws.navigate(2);
                ws.filter = b.id;
                ws.thread = ws.chats.find((c) => c.bot === b.id)?.thread || '';
              "
            >
              查看会话
            </button>
            <button
              v-if="!ws.demo || !['personal', 'team'].includes(b.id)"
              class="btn"
              @click="act(b, 'remove')"
            >
              移除
            </button>
          </div>
        </div>
      </div>
      <p v-if="!ws.bots.length" class="empty">还没有机器人，点击右上角添加。</p>
    </template>
    <template v-else-if="ws.page === 3">
      <p class="lead">
        {{
          ws.demo
            ? "预览图片或下载示例文件。"
            : "附件临时缓存最长 24 小时，网关重启或缓存淘汰后仅保留文件信息。"
        }}
      </p>
      <div class="cards">
        <template v-for="m in files" :key="m.id"
          ><div class="card" v-for="(_, i) in m.attachments" :key="i">
            <Attachment :ws="ws" :message="m" :index="i" />
            <button
              class="row tr"
              @click="
                ws.navigate(2);
                ws.thread = m.thread;
                ws.opened = true;
              "
            >
              <span class="grow ellipsis">{{ m.chat }}</span><small
                >{{ day(m.created) }} {{ clock(m.created) }}</small
              ><Icon name="next" />
            </button></div
        ></template>
      </div>
      <p v-if="!files.length" class="empty">暂无附件</p>
      <button class="btn" v-if="more" @click="loadFiles(true)">加载更多</button>
    </template>
    <template v-else-if="ws.page === 4">
      <p class="lead">
        通过 BOTBRIDGE_WEBHOOK_URL 和 BOTBRIDGE_WEBHOOK_SECRET
        配置事件回调。以下为数据格式示例。
      </p>
      <div class="card">
        <h3>事件订阅</h3>
        <div class="row between tr">
          回调状态<span>{{
            ws.demo ? "演示模式" : ws.status.webhook ? "已配置" : "未配置"
          }}</span>
        </div>
        <div class="row between tr">签名算法<span>HMAC-SHA256</span></div>
        <div class="row between tr">失败重试<span>总计最多 3 次</span></div>
        <div class="row wrap">
          <button
            class="btn"
            :class="{ yellow: i === event }"
            v-for="(hook, i) in hooks"
            :key="hook"
            @click="event = i"
          >
            {{ hook }}
          </button>
        </div>
        <pre>{{ snippet }}</pre>
      </div>
    </template>
    <template v-else>
      <p class="lead">点击查看请求格式。真实网关启动后可访问 /docs。</p>
      <div class="table">
        <button
          v-for="r in api"
          :key="r[0] + r[1]"
          class="tr row"
          @click="
            endpoint = r;
            modal = 'api';
          "
        >
          <b class="pill" :class="{ green: r[0] === 'GET' }">{{ r[0] }}</b><code
            class="grow"
            >{{ r[1] }}</code
          ><span class="sub">{{ r[2] }}</span
          ><Icon name="next" />
        </button>
      </div>
    </template>
    <DialogBox
      v-if="modal"
      :title="
        modal === 'api'
          ? endpoint[2]
          : modal === 'add'
            ? '添加机器人'
            : modal === 'qr'
              ? '微信扫码登录'
              : modal === 'remove'
                ? '移除机器人'
                : '停止机器人'
      "
      @dismiss="dismiss"
    >
      <form v-if="modal === 'add'" @submit.prevent="register">
        <label
          >名称<input
            required
            class="form"
            :pattern="ws.demo ? undefined : '[A-Za-z0-9_\\-]{1,64}'"
            v-model="id"
            maxlength="64"
            :placeholder="
              ws.demo ? '输入机器人名称' : '英文、数字、下划线或短横线'
            "
        /></label>
        <label
          >接入渠道<select class="form" v-model="platform">
            <option value="ilink">个人微信 iLink</option>
            <option value="wecom">企业微信</option>
          </select></label
        >
        <p v-if="ws.demo">仅模拟注册，无需填写真实凭据。</p>
        <template v-else-if="platform === 'wecom'"
          ><label
            >Bot ID<input
              required
              class="form"
              v-model="botId"
              autocomplete="off" /></label
          ><label
            >Secret<input
              required
              class="form"
              v-model="secret"
              type="password"
              autocomplete="new-password" /></label
        ></template>
        <button class="btn yellow" :disabled="busy || !id.trim()">
          {{ ws.demo ? "添加到演示列表" : "注册机器人" }}
        </button>
      </form>
      <template v-else-if="modal === 'qr'"
        ><img v-if="qr" :src="qr" alt="登录二维码" class="qrcode" />
        <p>{{ phase }}</p></template
      >
      <template v-else-if="modal === 'api'">
        <pre
          >{{ endpoint[0] }} {{ endpoint[1]
          }}{{
            endpoint[1] === "/health"
              ? ""
              : "\nAuthorization: Bearer $BOTBRIDGE_API_KEY"
          }}</pre>
        <pre v-if="endpoint[3]">{{ endpoint[3] }}</pre>
      </template>
      <template v-else-if="activeBot"
        ><p>
          {{ ws.botName(activeBot.id) }} 将停止收发消息。{{
            modal === "remove"
              ? "同时移除本地注册和登录记录，已保存的会话仍按保留期清理。"
              : ""
          }}
        </p>
        <button
          class="btn yellow"
          :disabled="busy"
          @click="change(activeBot, modal)"
        >
          确认{{ modal === "remove" ? "移除" : "停止" }}
        </button></template
      >
      <p v-if="error" class="error">{{ error }}</p>
    </DialogBox>
  </section>
</template>
