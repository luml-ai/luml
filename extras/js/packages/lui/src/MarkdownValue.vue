<script setup lang="ts">
import { computed, inject } from 'vue'
import { marked } from 'marked'
import DOMPurify from 'dompurify'
import 'github-markdown-css/github-markdown.css'
import { hasMarkdownContent, MarkdownRendererKey, markdownStates } from './value'

const props = defineProps<{ source: string }>()
const render = inject(MarkdownRendererKey, (source: string) =>
  marked.parse(source, { async: false }),
)
const html = computed(() => {
  try {
    const result = DOMPurify.sanitize(render(props.source))
    return hasMarkdownContent(result) ? result : ''
  } catch {
    return ''
  }
})
</script>

<template>
  <div v-if="html" class="markdown-body" v-html="html" />
  <markdownStates.errorComponent v-else />
</template>
<style scoped>
.markdown-body {
  background: var(--p-transparent);
  color: var(--p-text-color);
}
</style>
