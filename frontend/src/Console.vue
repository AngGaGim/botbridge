<script setup lang="ts">
import { ref } from "vue";
import { workspace } from "./workspace";
import { asset, navs } from "./types";
import Icon from "./components/Icon.vue";
import DialogBox from "./components/DialogBox.vue";
import Inbox from "./components/Inbox.vue";
import Pages from "./components/Pages.vue";
const props = defineProps<{ token: string }>();
const emit = defineEmits(["connect", "exit", "invalid"]);
const ws = workspace(props.token, () => emit("invalid"));
const settings = ref(false);
function mode() {
  settings.value = false;
  ws.navOpen = false;
  if (ws.demo) emit("connect");
  else emit("exit");
}
</script>
<template>
  <div
    id="shell"
    :class="{ navopen: ws.navOpen }"
    @keydown.esc="ws.navOpen = false"
  >
    <div id="scrim" @click="ws.navOpen = false"></div>
    <aside>
      <button class="brand" @click="ws.navigate(2)">
        <img :src="asset('logo.svg')" width="36" height="36" alt="" /><span
          >BotBridge</span
        >
      </button>
      <nav>
        <template v-for="([icon, name], i) in navs" :key="name">
          <div class="navtitle" v-if="i === 0 || i === 4">
            {{ i ? "开发工具" : "工作空间" }}
          </div>
          <button
            class="nav"
            :class="{ active: ws.page === i }"
            :title="name"
            :aria-label="name"
            @click="ws.navigate(i)"
          >
            <Icon :name="icon" /><span>{{ name }}</span
            ><span v-if="i === 2 && ws.unread" class="badge">{{
              ws.unread
            }}</span>
          </button>
        </template>
      </nav>
      <div class="grow"></div>
      <button
        class="demo"
        @click="ws.demo ? mode() : (settings = true)"
        :title="ws.demo ? '连接网关' : '查看连接'"
      >
        <span class="dot" :class="{ live: !ws.demo && !ws.offline }"></span
        ><span>{{
          ws.demo
            ? "演示模式 · 连接网关"
            : ws.offline
              ? "连接中断"
              : "网关已连接"
        }}</span
        ><Icon :name="ws.demo ? 'next' : 'info'" />
      </button>
      <div class="profile row">
        <button class="me" @click="settings = true">
          {{ ws.demo ? "G" : "B" }}
        </button>
        <div class="grow">
          <strong>{{ ws.demo ? "GaGim" : "BotBridge" }}</strong>
          <div class="sub">管理员</div>
        </div>
        <button class="icon" title="设置" @click="settings = true">
          <Icon name="gear" />
        </button>
      </div>
    </aside>
    <main :class="{ showchat: ws.opened }">
      <Inbox v-if="ws.page === 2" :ws="ws" @connect="mode" />
      <Pages v-else :ws="ws" @connect="mode" />
    </main>
  </div>
  <DialogBox title="工作空间" v-if="settings" @dismiss="settings = false">
    <p>
      {{
        ws.demo
          ? "当前使用虚构示例。演示消息、附件和机器人仅保存在本页，刷新后重置。"
          : "仅连接当前站点的网关。退出后清除页面中的密钥与会话，不影响运行中的机器人。"
      }}
    </p>
    <p v-if="!ws.demo">
      会话记录 ·
      {{ ws.status.history_days ? ws.status.history_days + " 天" : "未开启" }}
    </p>
    <button class="btn yellow" @click="mode">
      {{ ws.demo ? "连接网关" : "退出并返回演示" }}
    </button></DialogBox
  >
  <div id="toast" role="status" v-if="ws.notice || ws.offline">
    {{ ws.notice || ws.offline }}
  </div>
</template>
