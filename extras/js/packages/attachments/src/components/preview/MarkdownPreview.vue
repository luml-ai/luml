<template>
  <div class="markdown-body" v-html="renderMarkdown(source)" />
</template>

<script setup lang="ts">
import 'github-markdown-css/github-markdown.css'
import { renderMarkdown } from '../../utils/renderMarkdown'

defineProps<{ source: string }>()
</script>

<style scoped>
.markdown-body {
  background-color: transparent;
  color: var(--p-text-color);
}

.markdown-body :deep(tr) {
  background-color: transparent !important;
}

.markdown-body :deep(th:empty) {
  display: none !important;
}
</style>
