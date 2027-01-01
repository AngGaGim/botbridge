import { computed, onMounted, onUnmounted, ref, watch, reactive } from "vue";
import { sample } from "./demo";
import { client } from "./api";
import { type Chat, type Bot, type Message, navs } from "./types";
export function workspace(secret: string, exit: () => void) {
  const demo = !secret,
    api = client(secret, exit);
  const initial = demo ? sample() : { bots: [], chats: [], messages: {} };
  const bots = ref<Bot[]>(initial.bots),
    chats = ref<Chat[]>(initial.chats);
  const page = ref(2),
    thread = ref(chats.value[0]?.thread || ""),
    opened = ref(false);
  const history = ref<Record<string, Message[]>>(initial.messages);
  const status = ref({ history_days: demo ? 30 : 0, webhook: demo }),
    offline = ref(""),
    notice = ref(""),
    loaded = ref(demo);
  const tab = ref(0),
    filter = ref(""),
    query = ref(""),
    navOpen = ref(false);
  let timer: number,
    poll: number,
    serial = 0;
  const localURLs = new Set<string>();
  function local(file: Blob) {
    const url = URL.createObjectURL(file);
    localURLs.add(url);
    return url;
  }
  function toast(text: unknown) {
    notice.value = text instanceof Error ? text.message : String(text);
    clearTimeout(timer);
    timer = window.setTimeout(() => (notice.value = ""), 3400);
  }
  const current = computed(() =>
    chats.value.find((c) => c.thread === thread.value),
  );
  const unread = computed(() => chats.value.reduce((n, c) => n + c.unread, 0));
  const botName = (id: string) =>
    bots.value.find((b) => b.id === id)?.name || id;
  function navigate(n: number) {
    page.value = n;
    navOpen.value = false;
    opened.value = false;
    query.value = "";
    filter.value = "";
    tab.value = 0;
  }
  function choose(c: Chat) {
    if (page.value !== 2) navigate(2);
    thread.value = c.thread;
    opened.value = true;
  }
  async function refresh() {
    if (demo) return;
    const ticket = ++serial;
    try {
      const [list, meta] = await Promise.all([
        api.get<Bot[]>("bots"),
        api.get<typeof status.value>("console"),
      ]);
      const rows: Chat[] = [];
      if (meta.history_days) {
        for (;;) {
          const chunk = await api.get<Chat[]>(
            "conversations?limit=200&offset=" + rows.length,
          );
          if (ticket !== serial) return;
          rows.push(...chunk);
          if (chunk.length < 200) break;
        }
      }
      if (ticket !== serial) return;
      const seen = new Set<string>();
      bots.value = list;
      status.value = meta;
      chats.value = rows.filter(
        (c) => !seen.has(c.thread) && seen.add(c.thread),
      );
      if (!current.value) {
        thread.value = chats.value[0]?.thread || "";
        opened.value = false;
      }
      offline.value = "";
      loaded.value = true;
    } catch (err) {
      if (ticket === serial)
        offline.value = String(err instanceof Error ? err.message : err);
    }
  }
  async function pref(c: Chat, props: { seen?: number; pinned?: boolean }) {
    if (!demo) await api.post("conversations/" + c.thread, props, "PATCH");
    const found = chats.value.find((x) => x.thread === c.thread);
    if (!found) return;
    if (props.seen !== undefined && found.latest <= props.seen)
      found.unread = 0;
    if (props.pinned !== undefined) found.pinned = Number(props.pinned);
  }
  async function send(c: Chat, text: string, file?: File) {
    const kind = file
      ? file.type.startsWith("image/")
        ? "image"
        : "file"
      : "text";
    if (!demo) {
      let body: Record<string, string> = { text };
      if (file) {
        const form = new FormData();
        form.append("file", file);
        const media = await api.post("media?type=" + kind, form);
        body = { type: kind, media_id: media.media_id };
      }
      await api.post("conversations/" + c.thread + "/messages", body);
      await refresh();
      return;
    }
    const created = new Date().toISOString(),
      seq = Date.now();
    const attachments = file
      ? [
          {
            type: kind,
            name: file.name,
            url: local(file),
            size: file.size,
            available: true,
          },
        ]
      : [];
    const msg = {
      ...c,
      created,
      seq,
      id: String(seq),
      sender: c.bot,
      text,
      outgoing: 1,
      kind,
      attachments,
    };
    history.value[c.thread].push(msg);
    Object.assign(c, {
      text,
      created,
      latest: seq,
      kind,
      attachments,
      total: c.total + 1,
    });
    chats.value = [c, ...chats.value.filter((x) => x.thread !== c.thread)];
    toast("仅在本页模拟发送");
  }
  const load = (c: Chat, before?: number, limit = 80) =>
    demo
      ? Promise.resolve(
          history.value[c.thread]
            .filter((m) => !before || m.seq < before)
            .slice(-limit),
        )
      : api
          .get<Message[]>(
            "conversations/" +
              c.thread +
              "/messages?limit=" +
              limit +
              (before ? "&before=" + before : ""),
          )
          .then((r) => r.reverse());
  async function all(c: Chat) {
    const rows: Message[] = [];
    while (true) {
      const part = await load(c, rows[0]?.seq, 200);
      rows.unshift(...part);
      if (part.length < 200) break;
    }
    return rows;
  }
  watch(page, (n) => (document.title = navs[n][1] + " · BotBridge"), {
    immediate: true,
  });
  onMounted(() => {
    if (!demo) {
      const run = async () => {
        if (!document.hidden) {
          await refresh();
        }
        if (!closed) poll = window.setTimeout(run, 4500);
      };
      void run();
    }
  });
  let closed = false;
  onUnmounted(() => {
    closed = true;
    serial++;
    clearTimeout(timer);
    clearTimeout(poll);
    api.close();
    localURLs.forEach((u) => URL.revokeObjectURL(u));
  });
  return reactive({
    demo,
    api,
    bots,
    chats,
    history,
    status,
    loaded,
    page,
    opened,
    navOpen,
    thread,
    tab,
    filter,
    query,
    offline,
    notice,
    current,
    unread,
    local,
    toast,
    navigate,
    choose,
    refresh,
    pref,
    send,
    load,
    all,
    botName,
  });
}
export type Workspace = ReturnType<typeof workspace>;
