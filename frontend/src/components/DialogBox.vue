<script setup lang="ts">
import { onMounted, ref } from "vue";
import Icon from "./Icon.vue";
defineProps<{ title: string }>();
const emit = defineEmits(["dismiss"]);
const el = ref<HTMLDialogElement>();
onMounted(() => el.value?.showModal());
</script>
<template>
  <dialog
    ref="el"
    @click.self="emit('dismiss')"
    @cancel.prevent="emit('dismiss')"
    :aria-label="title"
  >
    <div class="row between">
      <h2>{{ title }}</h2>
      <button
        class="icon"
        type="button"
        aria-label="关闭"
        @click="emit('dismiss')"
      >
        <Icon name="close" />
      </button>
    </div>
    <div class="body"><slot /></div>
  </dialog>
</template>
