<script setup lang="ts">
import { icons } from "../icons";
defineProps<{ name: string }>();
</script>
<template>
  <svg class="i" aria-hidden="true" viewBox="0 0 24 24">
    <path :stroke-width="name === 'more' ? 3 : 1.8" :d="icons[name]" />
  </svg>
</template>
