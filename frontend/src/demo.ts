import {
  asset,
  type Bot,
  type Chat,
  type Message,
  type FileMeta,
} from "./types";
const poster: FileMeta = {
  type: "image",
  name: "山野计划.svg",
  url: asset("landscape.svg"),
  available: true,
};
const guide: FileMeta = {
  type: "file",
  name: "山野计划 · 活动手册.pdf",
  url: asset("guide.pdf"),
  size: 161462,
  available: true,
};
const seeds: [string, number, number, string, string][] = [
  ["林知夏", 0, 0, "10:32", ""],
  ["陈宇航", 1, 2, "10:26", "你好，怎么添加新的机器人？"],
  ["产品设计组", 1, 0, "10:15", "周五的评审会改到下午三点。"],
  ["苏沐晴", 0, 1, "09:58", "报名之后还能修改信息吗？"],
  ["周明远", 1, 0, "09:41", "好的，已经收到，谢谢！"],
  ["橘子汽水", 0, 0, "09:23", ""],
  ["许一诺", 0, 1, "15:20", "麻烦再发一份活动手册吧"],
  ["户外交流群", 1, 0, "13:30", "那我们周末见！"],
  ["沈星遥", 0, 0, "16:20", "这条路线适合新手吗？"],
  ["王子安", 1, 0, "15:10", "我这边已经连接成功了"],
];
export function sample() {
  const bots: Bot[] = [
    {
      name: "小桥助手",
      platform: "ilink",
      status: "connected",
      id: "personal",
    },
    {
      name: "企业服务助手",
      platform: "wecom",
      status: "connected",
      id: "team",
    },
  ];
  const messages: Record<string, Message[]> = {};
  const chats: Chat[] = seeds.map(([name, p, unread, time, text], i) => {
    const { id: bot, platform } = bots[p],
      thread = "demo_chat_0" + (i + 1);
    const make = (
      t: string,
      text: string,
      outgoing = 0,
      attachments: FileMeta[] = [],
    ): Message => {
      const d = new Date();
      d.setDate(d.getDate() - Math.max(0, Math.floor(i / 2) - 2));
      d.setHours(...(t.split(":").map(Number) as [number, number]), 0, 0);
      return {
        seq: d.getTime(),
        id: thread + t,
        thread,
        bot,
        chat: name,
        sender: outgoing ? bot : name,
        platform,
        created: d.toISOString(),
        text,
        outgoing,
        attachments,
        kind: attachments[0]?.type || "text",
        writable: true,
      };
    };
    const rows =
      i === 0
        ? [
            make("10:28", "早上好，能发我一份这周的活动海报吗？"),
            make("10:29", "早上好！这是本周的「山野计划」活动海报。", 1, [
              poster,
            ]),
            make("10:31", "收到啦，活动手册也一起发我一份吧～"),
            make("10:32", "", 1, [guide]),
          ]
        : [make(time, text, 0, i === 5 ? [poster] : [])];
    if (i === 1) rows.unshift(make("10:25", "我刚开通了企业微信。"));
    messages[thread] = rows;
    const last = rows.at(-1)!;
    return {
      ...last,
      avatar: i,
      latest: last.seq,
      pinned: i === 0 ? 1 : 0,
      total: rows.length,
      unread,
    };
  });
  return { bots, chats, messages };
}
