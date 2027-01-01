<script setup lang="ts">
import { ref, onUnmounted, computed } from "vue";
import { download, type Message } from "../types";
import type { Workspace } from "../workspace";
import Icon from "./Icon.vue";
import DialogBox from "./DialogBox.vue";
const props = defineProps<{ ws: Workspace; message: Message; index: number }>();
const file = computed(() => props.message.attachments[props.index]);
const source = ref(""),
  preview = ref(false),
  busy = ref(false);
const link = computed(() => file.value.url || source.value);
let gone = false;
onUnmounted(() => {
  gone = true;
  if (source.value) URL.revokeObjectURL(source.value);
});
async function open() {
  if (busy.value || !file.value.available) return;
  busy.value = true;
  try {
    if (!link.value) {
      const data = await props.ws.api.file(
        "attachments/" + props.message.id + "/" + props.index,
      );
      if (gone) return;
      source.value = URL.createObjectURL(data);
    }
    if (file.value.type === "image") preview.value = true;
    else download(link.value, file.value.name);
  } catch (err) {
    props.ws.toast(err);
  } finally {
    busy.value = false;
  }
}
</script>
<template>
  <button v-if="file.type === 'image' && link" class="poster" @click="open">
    <img :src="link" :alt="file.name" @load="$emit('loaded')" />
  </button>
  <button
    v-else
    class="row file"
    :disabled="!file.available || busy"
    @click="open"
  >
    <span v-if="file.name.toLowerCase().endsWith('.pdf')" class="pdf">PDF</span
    ><Icon v-else :name="file.type === 'image' ? 'image' : 'folder'" />
    <div class="grow">
      <strong class="ellipsis">{{ file.name }}</strong>
      <div class="sub">
        {{
          busy
            ? "正在获取…"
            : !file.available
              ? "附件已过期"
              : file.size
                ? Math.ceil(file.size / 1024) + " KB"
                : file.type === "image"
                  ? "点击加载图片"
                  : "下载附件"
        }}
      </div>
    </div>
    <Icon v-if="file.available" name="download" />
  </button>
  <DialogBox
    v-if="preview"
    class="large"
    :title="file.name"
    @dismiss="preview = false"
    ><img class="artwork" :src="link" :alt="file.name" /><button
      class="btn"
      @click="download(link, file.name)"
    >
      <Icon name="download" />下载图片
    </button></DialogBox
  >
</template>
