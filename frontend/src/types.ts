export const asset = (file: string) => import.meta.env.BASE_URL + file;
export type Platform = "ilink" | "wecom";
export const platforms = { ilink: "微信 iLink", wecom: "企业微信" };
export interface Bot {
  id: string;
  name?: string;
  platform: Platform;
  status: string;
  login_id?: string;
}
export interface FileMeta {
  name: string;
  type: string;
  size?: number;
  available: boolean;
  url?: string;
}
interface Summary {
  thread: string;
  chat: string;
  bot: string;
  platform: Platform;
  text: string;
  created: string;
  kind: string;
  attachments: FileMeta[];
  writable: boolean;
}
export interface Chat extends Summary {
  avatar?: number;
  total: number;
  latest: number;
  unread: number;
  pinned: number;
}
export interface Message extends Summary {
  seq: number;
  id: string;
  sender: string;
  outgoing: number;
}
export const navs = [
  ["grid", "运行概览"],
  ["bot", "机器人管理"],
  ["chat", "会话记录"],
  ["folder", "媒体文件"],
  ["hook", "Webhook"],
  ["code", "API 接口"],
];
export const clock = (s: string) => new Date(s).toTimeString().slice(0, 5);
export function day(s: string) {
  const d = new Date(s),
    today = new Date();
  if (d.toDateString() === today.toDateString()) return "今天";
  today.setDate(today.getDate() - 1);
  if (d.toDateString() === today.toDateString()) return "昨天";
  return d.toLocaleDateString("zh-CN", {
    month: "numeric",
    day: "numeric",
    ...(today.getFullYear() !== d.getFullYear() ? { year: "numeric" } : {}),
  });
}
export function preview(m: Summary) {
  return (
    m.text ||
    m.attachments
      .map((a) => (a.type === "image" ? "[图片]" : "[文件] " + a.name))
      .join(" ") ||
    "[" + m.kind + "]"
  );
}
export function download(url: string, name: string) {
  const a = document.createElement("a");
  a.href = url;
  a.download = name;
  a.click();
}
export function save(blob: Blob, name: string) {
  const url = URL.createObjectURL(blob);
  download(url, name);
  setTimeout(() => URL.revokeObjectURL(url), 30000);
}
