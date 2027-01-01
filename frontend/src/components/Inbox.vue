<script setup lang="ts">
import { computed, nextTick, onUnmounted, ref, watch } from "vue";
import type { Workspace } from "../workspace";
import {
  asset,
  clock,
  day,
  platforms,
  preview,
  save,
  type Chat,
  type Message,
} from "../types";
import Avatar from "./Avatar.vue";
import Icon from "./Icon.vue";
import DialogBox from "./DialogBox.vue";
import Attachment from "./Attachment.vue";
const { ws } = defineProps<{ ws: Workspace }>();
defineEmits(["connect"]);
const selected = computed(() => ws.current);
const searchHits = ref<string[]>([]),
  searching = ref(false);
const visible = computed(() =>
  ws.chats
    .filter((c) => {
      if (
        (ws.tab === 1 && !c.unread) ||
        (ws.tab === 2 && c.platform !== "ilink") ||
        (ws.tab === 3 && c.platform !== "wecom")
      )
        return false;
      if (ws.filter === ":pin" ? !c.pinned : ws.filter && c.bot !== ws.filter)
        return false;
      const q = ws.query.trim().toLowerCase();
      return (
        !q ||
        c.chat.toLowerCase().includes(q) ||
        preview(c).toLowerCase().includes(q) ||
        searchHits.value.includes(c.thread)
      );
    })
    .sort((a, b) => b.pinned - a.pinned),
);
watch(
  () => ws.query,
  (q, _, cleanup) => {
    searchHits.value = [];
    searching.value = !!q.trim();
    if (!searching.value) return;
    let stopped = false;
    const timer = setTimeout(async () => {
      try {
        if (ws.demo) {
          searchHits.value = Object.entries(ws.history)
            .filter(([, list]) =>
              list.some((m) =>
                preview(m).toLowerCase().includes(q.toLowerCase()),
              ),
            )
            .map(([key]) => key);
        } else {
          const res = await ws.api.get<string[]>(
            "conversations/search?q=" + encodeURIComponent(q.trim()),
          );
          if (!stopped) searchHits.value = res;
        }
      } catch (e) {
        ws.toast(e);
      } finally {
        if (!stopped) searching.value = false;
      }
    }, 200);
    cleanup(() => {
      stopped = true;
      clearTimeout(timer);
    });
  },
);
const mobile = window.matchMedia("(max-width:780px)"),
  small = ref(mobile.matches);
const resize = () => {
  small.value = mobile.matches;
};
mobile.addEventListener("change", resize);
const displayed = computed(
  () => !!selected.value && (!small.value || ws.opened),
);
const box = ref<HTMLDivElement>(),
  editor = ref<HTMLTextAreaElement>(),
  upload = ref<HTMLInputElement>();
const rows = ref<Message[]>([]),
  drafts = ref<Record<string, string>>({}),
  query = ref(""),
  results = ref<Message[]>([]);
const modal = ref(""),
  menu = ref(""),
  sending = ref(false),
  loading = ref(false),
  finding = ref(false);
const writable = computed(() => selected.value?.writable && !ws.offline);
const quick = [
  "您好，请问有什么可以帮您？",
  "收到，我马上为您处理。",
  "不客气，祝您今天愉快！",
];
const emoji = [
  "😊",
  "🙌",
  "🎉",
  "👍",
  "🙏",
  "😄",
  "🌿",
  "✨",
  "❤️",
  "👌",
  "☕",
  "👋",
];
const canLoad = computed(
  () =>
    !!selected.value &&
    rows.value.length > 0 &&
    rows.value.length < selected.value.total,
);
function bottom() {
  if (box.value) box.value.scrollTop = box.value.scrollHeight;
}
function closeOutside(e: MouseEvent) {
  if (!(e.target as HTMLElement).closest(".pop, [data-menu]")) menu.value = "";
}
document.addEventListener("click", closeOutside);
function toggle(k: string) {
  menu.value = menu.value === k ? "" : k;
}
function pick(c: Chat) {
  ws.choose(c);
  menu.value = "";
  modal.value = "";
}
async function markSeen() {
  const c = selected.value,
    seq = rows.value.at(-1)?.seq;
  if (
    !document.hidden &&
    displayed.value &&
    c?.unread &&
    seq &&
    seq >= c.latest &&
    box.value &&
    box.value.scrollHeight - box.value.scrollTop - box.value.clientHeight < 50
  ) {
    try {
      await ws.pref(c, { seen: seq });
    } catch (e) {
      ws.toast(e);
    }
  }
}
let ticket = 0;
onUnmounted(() => {
  ticket++;
  mobile.removeEventListener("change", resize);
  document.removeEventListener("click", closeOutside);
  document.removeEventListener("visibilitychange", markSeen);
});
document.addEventListener("visibilitychange", markSeen);
async function reload(clear = false) {
  const epoch = ++ticket,
    c = selected.value;
  if (clear) {
    rows.value = [];
    menu.value = modal.value = "";
  }
  if (!c || !displayed.value) {
    loading.value = false;
    return;
  }
  const id = rows.value.at(-1)?.seq;
  if (!clear && id === c.latest) {
    await markSeen();
    return;
  }
  const atEnd =
    !box.value ||
    box.value.scrollHeight - box.value.scrollTop - box.value.clientHeight < 65;
  loading.value = true;
  try {
    const part = await ws.load(c);
    if (epoch !== ticket) return;
    if (clear || !id || !part.some((m) => m.seq === id)) rows.value = part;
    else
      rows.value = rows.value.filter((m) => m.seq < part[0].seq).concat(part);
    await nextTick();
    if (clear || atEnd) bottom();
    await markSeen();
  } catch (e) {
    ws.toast(e);
  } finally {
    if (epoch === ticket) loading.value = false;
  }
}
watch(
  () => [ws.thread, displayed.value] as const,
  () => reload(true),
  { immediate: true },
);
watch(
  () => ws.current?.latest,
  () => reload(),
);
async function older() {
  const c = selected.value,
    b = box.value;
  if (!c || !b || !rows.value.length || loading.value) return;
  const epoch = ++ticket,
    old = b.scrollHeight;
  loading.value = true;
  try {
    const part = await ws.load(c, rows.value[0].seq);
    if (epoch !== ticket) return;
    rows.value = part.concat(rows.value);
    await nextTick();
    b.scrollTop += b.scrollHeight - old;
  } catch (e) {
    ws.toast(e);
  } finally {
    if (epoch === ticket) loading.value = false;
  }
}
async function pin() {
  menu.value = "";
  const c = selected.value;
  if (c)
    try {
      await ws.pref(c, { pinned: !c.pinned });
    } catch (e) {
      ws.toast(e);
    }
}
async function find() {
  const c = selected.value;
  if (!c) return;
  modal.value = "find";
  query.value = "";
  results.value = [];
  finding.value = true;
  try {
    const all = await ws.all(c);
    if (ws.thread === c.thread) results.value = all;
  } catch (e) {
    ws.toast(e);
  } finally {
    finding.value = false;
  }
}
async function locate(seq: number) {
  rows.value = results.value;
  modal.value = "";
  await nextTick();
  const el = document.getElementById("m" + seq);
  el?.scrollIntoView({ block: "center" });
  el?.animate([{ background: "#ffe58580" }, { background: "transparent" }], {
    duration: 1800,
  });
}
async function exportChat() {
  const c = selected.value;
  if (!c) return;
  menu.value = "";
  try {
    const records = await ws.all(c);
    const text = records
      .map(
        (m) =>
          new Date(m.created).toLocaleString("zh-CN") +
          "  " +
          m.sender +
          "\n" +
          m.text +
          m.attachments.map((f) => "\n[" + f.name + "]").join(""),
      )
      .join("\n\n");
    save(
      new Blob([ws.demo ? "BotBridge · 演示记录\n" : "", text], {
        type: "text/plain;charset=utf-8",
      }),
      c.chat + "-会话记录.txt",
    );
  } catch (e) {
    ws.toast(e);
  }
}
function insert(str: string) {
  const input = editor.value;
  if (!input) return;
  input.setRangeText(str, input.selectionStart, input.selectionEnd, "end");
  drafts.value[ws.thread] = input.value;
  menu.value = "";
  input.focus();
}
async function send(file?: File) {
  const c = selected.value;
  if (!c || sending.value || !writable.value) return;
  const text = file ? "" : (drafts.value[c.thread] || "").trim();
  if (!file && !text) {
    editor.value?.focus();
    return ws.toast("请先输入消息");
  }
  if (file && (!file.size || file.size > 10 * 1024 ** 2))
    return ws.toast("请选择 10 MiB 以内的非空文件");
  sending.value = true;
  try {
    await ws.send(c, text, file);
    if (!file) drafts.value[c.thread] = "";
    if (c.thread === ws.thread) {
      await nextTick();
      bottom();
    }
  } catch (e) {
    ws.toast(e);
  } finally {
    sending.value = false;
    await nextTick();
    if (c.thread === ws.thread) editor.value?.focus();
  }
}
function chooseFile(image: boolean) {
  if (upload.value) {
    upload.value.accept = image ? "image/*" : "";
    upload.value.click();
  }
}
const pending = ref<{ thread: string; file: File }>();
function confirmFile() {
  const attachment = pending.value;
  pending.value = undefined;
  if (attachment?.thread === ws.thread) void send(attachment.file);
}
watch(
  () => ws.thread,
  () => {
    pending.value = undefined;
  },
);
function fileSelected(e: Event) {
  const input = e.target as HTMLInputElement,
    file = input.files?.[0];
  if (file) {
    if (file.size < 1 || file.size > 10 * 1024 * 1024)
      ws.toast("请选择 10 MiB 以内的非空文件");
    else if (ws.demo) void send(file);
    else pending.value = { thread: ws.thread, file };
  }
  input.value = "";
}
</script>
<template>
  <section class="list" @keydown.esc="menu = ''">
    <div class="top">
      <div class="row">
        <button
          class="icon mobile"
          aria-label="导航"
          @click="ws.navOpen = true"
        >
          <Icon name="menu" />
        </button>
        <h1 class="grow">会话记录</h1>
        <button v-if="ws.demo" class="mobile sub" @click="$emit('connect')">
          连接网关
        </button>
        <div class="anchor">
          <button
            data-menu
            class="icon"
            :class="{ pressed: ws.filter }"
            title="筛选会话"
            @click="toggle('filter')"
          >
            <Icon name="filter" />
          </button>
          <div v-if="menu === 'filter'" class="pop">
            <button
              v-for="[k, v] in [
                ['', '全部会话'],
                [':pin', '仅看置顶'],
                ...ws.bots.map((b) => [b.id, ws.botName(b.id)]),
              ]"
              :key="k"
              :class="{ on: ws.filter === k }"
              @click="
                ws.filter = k;
                ws.tab = 0;
                menu = '';
              "
            >
              {{ v }}
            </button>
          </div>
        </div>
      </div>
      <label class="search"
        ><Icon name="search" /><input
          type="search"
          placeholder="搜索联系人或消息"
          maxlength="256"
          v-model="ws.query"
      /></label>
    </div>
    <div class="tab">
      <button
        v-for="(name, n) in ['全部', '未读', '个人微信', '企业微信']"
        :key="name"
        :class="{ on: n === ws.tab }"
        @click="
          ws.tab = n;
          ws.filter = '';
        "
      >
        {{ name }}<b v-if="n === 1 && ws.unread">{{ ws.unread }}</b>
      </button>
    </div>
    <div id="people">
      <button
        v-for="c in visible"
        :key="c.thread"
        class="person"
        :class="{ selected: c.thread === ws.thread }"
        @click="pick(c)"
      >
        <Avatar :chat="c" badge /><span class="grow"
          ><span class="row"
            ><span class="name ellipsis">{{ c.chat }}</span
            ><Icon v-if="c.pinned" name="pin" /><span class="grow"></span
            ><time>{{
              day(c.created) === "今天" ? clock(c.created) : day(c.created)
            }}</time></span
          ><span class="row preview"
            ><span class="grow ellipsis">{{ preview(c) }}</span
            ><span v-if="c.unread" class="badge">{{ c.unread }}</span></span
          ></span
        >
      </button>
      <div v-if="!visible.length" class="empty">
        <p v-if="!ws.loaded || searching">正在加载…</p>
        <p v-else-if="!ws.status.history_days">
          会话存储未开启。设置 BOTBRIDGE_HISTORY_DAYS 后重启网关。
        </p>
        <p v-else-if="ws.chats.length">没有符合条件的会话</p>
        <p v-else>暂无新会话。连接机器人后，收到的消息将在这里显示。</p>
        <button v-if="!ws.bots.length" class="btn" @click="ws.navigate(1)">
          管理机器人
        </button>
      </div>
    </div>
  </section>
  <section class="conversation" v-if="selected" @keydown.esc="menu = ''">
    <div class="chathead row">
      <button
        class="icon back"
        aria-label="返回会话列表"
        @click="ws.opened = false"
      >
        <Icon name="back" />
      </button>
      <Avatar :chat="selected" />
      <div class="grow">
        <h2 class="ellipsis">{{ selected.chat }}</h2>
        <div class="row sub">
          <img
            class="platform"
            alt=""
            :src="asset(selected.platform + '.svg')"
          /><span class="ellipsis"
            >{{ platforms[selected.platform] }} · {{ ws.botName(selected.bot)
            }}{{ selected.writable ? "" : "（未连接）" }}</span
          >
        </div>
      </div>
      <div class="row tools">
        <button class="icon" title="查找聊天记录" @click="find">
          <Icon name="search" />
        </button>
        <button class="icon" title="会话详情" @click="modal = 'details'">
          <Icon name="panel" />
        </button>
        <div class="anchor">
          <button
            data-menu
            class="icon"
            aria-label="更多操作"
            @click="toggle('more')"
          >
            <Icon name="more" />
          </button>
          <div v-if="menu === 'more'" class="pop">
            <button @click="pin">
              <Icon name="pin" />{{
                selected.pinned ? "取消置顶" : "置顶会话"
              }}</button
            ><button @click="exportChat">
              <Icon name="download" />导出记录
            </button>
          </div>
        </div>
      </div>
    </div>
    <div class="history" ref="box" @scroll="markSeen">
      <button v-if="canLoad" @click="older" class="sub older">
        加载更早消息
      </button>
      <p v-if="!rows.length" class="empty">
        {{ loading ? "正在读取消息…" : "暂无消息" }}
      </p>
      <template v-for="(m, i) in rows" :key="m.id">
        <div
          v-if="i === 0 || day(m.created) !== day(rows[i - 1].created)"
          class="row date"
        >
          {{ day(m.created) }}
        </div>
        <div :id="'m' + m.seq" class="msg" :class="{ out: m.outgoing }">
          <div v-if="m.outgoing" class="botimg">
            <img :src="asset('bot.svg')" width="24" height="24" alt="机器人" />
          </div>
          <Avatar v-else :chat="selected" />
          <div class="bubbles">
            <small v-if="!m.outgoing && m.sender !== m.chat" class="sub">{{
              m.sender
            }}</small>
            <div v-if="m.text || !m.attachments.length" class="bubble">
              {{ m.text || preview(m) }}
            </div>
            <Attachment
              v-for="(file, j) in m.attachments"
              :key="j"
              :ws="ws"
              :message="m"
              :index="j"
              @loaded="ws.demo && bottom()"
            />
            <div
              class="stamp row"
              :title="new Date(m.created).toLocaleString()"
            >
              {{ clock(m.created)
              }}<Icon v-if="m.outgoing" aria-label="已提交" name="tick" />
            </div>
          </div></div
      ></template>
    </div>
    <div class="composer">
      <div class="row bar">
        <button data-menu class="icon" title="表情" @click="toggle('emoji')">
          <Icon name="smile" />
        </button>
        <button
          class="icon"
          title="发送图片"
          :disabled="!writable || sending"
          @click="chooseFile(true)"
        >
          <Icon name="image" />
        </button>
        <button
          class="icon"
          title="发送文件"
          :disabled="!writable || sending"
          @click="chooseFile(false)"
        >
          <Icon name="clip" /></button
        ><span class="divider"></span>
        <button
          data-menu
          class="icon"
          title="快捷回复"
          @click="toggle('quick')"
        >
          <Icon name="bolt" />
        </button>
        <div
          v-if="['quick', 'emoji'].includes(menu)"
          class="pop"
          :class="{ emoji: menu === 'emoji' }"
        >
          <button
            v-for="v in menu === 'quick' ? quick : emoji"
            :key="v"
            @click="insert(v)"
          >
            {{ v }}
          </button>
        </div>
        <input ref="upload" hidden type="file" @change="fileSelected" />
      </div>
      <textarea
        ref="editor"
        rows="2"
        v-model="drafts[ws.thread]"
        maxlength="20000"
        :disabled="!writable || sending"
        :placeholder="writable ? '输入消息…' : '请先连接原机器人账号'"
        @keydown.enter.exact="
          (e) => {
            if (!e.isComposing) {
              e.preventDefault();
              send();
            }
          }
        "
      ></textarea>
      <div class="row between">
        <span class="sub hint">{{
          ws.demo
            ? "Enter 发送，Shift + Enter 换行"
            : "真实会话 · Enter 发送，Shift + Enter 换行"
        }}</span><span class="mobile sub">{{
          ws.demo ? "演示模式 · 仅本地预览" : "真实会话"
        }}</span>
        <button
          class="btn yellow"
          :disabled="!writable || sending"
          @click="send()"
        >
          {{ sending ? "发送中…" : "发送" }}<Icon name="send" />
        </button>
      </div>
    </div>
    <DialogBox
      v-if="pending"
      title="确认发送附件"
      @dismiss="pending = undefined"
    >
      <p>
        将通过 {{ ws.botName(selected.bot) }} 发送到
        <strong>{{ selected.chat }}</strong>。
      </p>
      <div class="tr">
        {{ pending.file.name }} · {{ Math.ceil(pending.file.size / 1024) }} KB
      </div>
      <div class="row">
        <button class="btn" @click="pending = undefined">取消</button
        ><button
          class="btn yellow"
          :disabled="!writable || sending"
          @click="confirmFile"
        >
          确认发送
        </button>
      </div>
    </DialogBox>
    <DialogBox
      v-if="modal === 'details'"
      title="会话详情"
      @dismiss="modal = ''"
    >
      <div class="row">
        <Avatar :chat="selected" badge />
        <div class="grow">
          <h3>{{ selected.chat }}</h3>
          <div class="sub">{{ platforms[selected.platform] }}</div>
        </div>
      </div>
      <div class="row between tr">
        接入机器人 <b>{{ ws.botName(selected.bot) }}</b>
      </div>
      <div class="row between tr">
        消息总数 <b>{{ selected.total }} 条</b>
      </div>
      <p class="sub">会话 ID<br />{{ ws.thread }}</p>
      <button class="btn" @click="exportChat">
        <Icon name="download" />导出对话记录
      </button></DialogBox
    >
    <DialogBox
      v-if="modal === 'find'"
      title="查找聊天记录"
      @dismiss="modal = ''"
    >
      <label class="search"
        ><Icon name="search" /><input
          v-model="query"
          placeholder="搜索当前对话"
          type="search"
      /></label>
      <p v-if="finding">正在查找…</p>
      <button
        v-for="m in results.filter((x) =>
          preview(x).toLowerCase().includes(query.toLowerCase()),
        )"
        :key="m.id"
        class="row tr"
        @click="locate(m.seq)"
      >
        <span class="grow ellipsis">{{ preview(m) }}</span><span class="sub"
          >{{ day(m.created) }} {{ clock(m.created) }}</span
        >
      </button>
      <p
        v-if="
          !finding &&
          !results.some((m) =>
            preview(m).toLowerCase().includes(query.toLowerCase()),
          )
        "
      >
        没有找到相关消息
      </p>
    </DialogBox>
  </section>
  <section class="conversation empty" v-else>
    <Icon name="chat" />
    <h2>
      {{
        !ws.loaded
          ? "正在连接网关"
          : ws.status.history_days
            ? "还没有聊天记录"
            : "会话存储未开启"
      }}
    </h2>
    <p v-if="ws.loaded">
      {{
        ws.status.history_days
          ? "在机器人管理中连接账号，等待第一条消息。"
          : "设置 BOTBRIDGE_HISTORY_DAYS=30 并重启，新消息将保留 30 天。"
      }}
    </p>
    <button class="btn yellow" @click="ws.navigate(1)">机器人管理</button>
  </section>
</template>
