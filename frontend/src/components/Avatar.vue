<script setup lang="ts">
import { asset, type Chat } from "../types";
defineProps<{ chat: Chat; badge?: boolean }>();
</script>
<template>
  <span class="avatar"
    ><img
      v-if="chat.avatar !== undefined"
      :src="asset('avatar' + chat.avatar + '.svg')"
      alt="" /><span v-else class="ident">{{
      chat.chat.slice(0, 2).toUpperCase()
    }}</span
    ><img
      v-if="badge"
      :src="asset(chat.platform + '.svg')"
      class="platform"
      alt=""
  /></span>
</template>
