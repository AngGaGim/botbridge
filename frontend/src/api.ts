const explanations: Record<string, string> = {
  "Duplicate bot": "这个机器人名称已经被使用。",
  "Unknown bot": "机器人已移除，请刷新。",
  "No valid iLink context; wait for an inbound message":
    "微信会话凭据已失效，请等待用户重新发来消息。",
  "Reconnect the original bot account":
    "请重新连接这段对话最初使用的机器人账号。",
  "Attachment expired or unavailable": "附件缓存已过期，只保留了文件记录。",
  "Platform attachment unavailable": "平台附件已失效或暂时无法下载。",
  "Delivery unconfirmed; do not blindly resend":
    "未确认投递结果，请核对后再决定是否重发。",
};
export function client(secret: string, onInvalid?: () => void) {
  const aborter = new AbortController();
  async function request(path: string, method = "GET", body?: unknown) {
    if (!secret) throw new Error("请先连接网关");
    const headers: Record<string, string> = {
      Authorization: "Bearer " + secret,
    };
    if (body !== undefined && !(body instanceof FormData))
      headers["Content-Type"] = "application/json";
    let res;
    try {
      res = await fetch("/v1/" + path, {
        method,
        headers,
        body: body instanceof FormData ? body : JSON.stringify(body),
        redirect: "error",
        cache: "no-store",
        signal: AbortSignal.any([aborter.signal, AbortSignal.timeout(60000)]),
      });
    } catch {
      throw new Error(
        method === "GET"
          ? "无法连接网关，请检查服务状态。"
          : "请求中断，请先核对操作结果，避免重复提交。",
      );
    }
    if (res.status === 401) {
      onInvalid?.();
      throw new Error("API Key 无效，请重新连接。");
    }
    if (!res.ok) {
      const data = await res.json().catch(() => ({}));
      throw new Error(
        explanations[data.detail] || data.detail || "网关错误 " + res.status,
      );
    }
    return res;
  }
  return {
    async get<T>(path: string): Promise<T> {
      return (await request(path)).json();
    },
    async post(path: string, body?: unknown, method = "POST") {
      return (await request(path, method, body)).json();
    },
    async file(path: string) {
      return (await request(path)).blob();
    },
    close() {
      aborter.abort();
    },
  };
}
export type Gateway = ReturnType<typeof client>;
