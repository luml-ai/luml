<script setup lang="ts">
import { computed, inject } from 'vue'
import { marked } from 'marked'
import DOMPurify from 'dompurify'
import 'github-markdown-css/github-markdown.css'
import { MarkdownRendererKey } from './value'

const props = defineProps<{ source: string }>()
const render = inject(MarkdownRendererKey, (source: string) =>
  marked.parse(source, { async: false }),
)
const html = computed(() => DOMPurify.sanitize(render(props.source)))
</script>

<template>
  <div class="markdown-body" v-html="html" />
</template>
<style scoped>
.markdown-body {
  background: var(--p-transparent);
  color: var(--p-text-color);
}
</style>
