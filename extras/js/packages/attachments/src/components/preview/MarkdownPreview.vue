<template>
  <div v-if="html" class="markdown-body" v-html="html" />
  <markdownStates.errorComponent v-else />
</template>

<script setup lang="ts">
import 'github-markdown-css/github-markdown.css'
import { computed } from 'vue'
import { hasMarkdownContent, markdownStates } from '@luml/lui'
import { renderMarkdown } from '../../utils/renderMarkdown'

const props = defineProps<{ source: string }>()
const html = computed(() => {
  try {
    const result = renderMarkdown(props.source)
    return hasMarkdownContent(result) ? result : ''
  } catch {
    return ''
  }
})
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
