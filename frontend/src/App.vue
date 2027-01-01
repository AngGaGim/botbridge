<script setup lang="ts">
import { ref } from "vue";
import Console from "./Console.vue";
import DialogBox from "./components/DialogBox.vue";
import { client } from "./api";
const key = ref(""),
  entry = ref(""),
  show = ref(false),
  busy = ref(false),
  error = ref("");
function close() {
  show.value = false;
  entry.value = "";
  error.value = "";
}
function logout() {
  key.value = "";
  close();
}
async function connect() {
  busy.value = true;
  error.value = "";
  const token = entry.value.trim();
  try {
    await client(token).get("console");
    if (show.value) {
      key.value = token;
      close();
    }
  } catch (e) {
    error.value = e instanceof Error ? e.message : "连接失败";
  } finally {
    busy.value = false;
  }
}
</script>
<template>
  <Console
    :key="key ? 'live' : 'demo'"
    :token="key"
    @connect="show = true"
    @exit="logout"
    @invalid="
      logout();
      show = true;
      error = '登录已失效，请重新连接。';
    "
  />
  <DialogBox v-if="show" title="连接 BotBridge 网关" @dismiss="close">
    <p>
      连接后显示真实机器人和会话，演示数据不会导入网关。密钥仅保留在当前页面内存中。
    </p>
    <form @submit.prevent="connect">
      <label
        >API Key<input
          class="form"
          type="password"
          required
          autocomplete="off"
          placeholder="BOTBRIDGE_API_KEY"
          v-model="entry"
      /></label>
      <p v-if="error" class="error" role="alert">{{ error }}</p>
      <button class="btn yellow" :disabled="busy || !entry.trim()">
        {{ busy ? "正在连接…" : "连接网关" }}
      </button>
    </form></DialogBox
  >
</template>
