<template>
  <div class="note">
    <CellMarkdownBlock :block="{ block: 'markdown', text }" />
  </div>
</template>

<script setup lang="ts">
import CellMarkdownBlock from '@/components/CellOutputTabContent/CellMarkdownBlock.vue'

// A note cell's markdown. The app styles it with github-markdown-css, whose colours follow the
// system setting; the demo maps them to the theme tokens (assets/css/markdown-theme.css), so
// tables, quotes, code blocks and checkboxes follow the app's light / dark switch. The rules
// below draw those elements the same way here.
defineProps<{ text: string }>()
</script>

<style scoped>
.note :deep(blockquote) {
  margin: 0 0 16px;
  padding: 0 1em;
  color: var(--p-text-muted-color);
  border-left: 0.25em solid var(--p-content-border-color);
}
.note :deep(pre) {
  margin: 0 0 16px;
  padding: 16px;
  border-radius: 6px;
  font-size: 85%;
  line-height: 1.45;
  overflow: auto;
  background: color-mix(in srgb, var(--p-text-color) 7%, transparent);
}
.note :deep(pre code) {
  padding: 0;
  background: transparent;
}
.note :deep(tr:nth-child(2n)) {
  background: color-mix(in srgb, var(--p-text-color) 7%, transparent);
}
.note :deep(ul:has(input[type='checkbox'])) {
  list-style: none;
  padding-left: 0.5em;
}
.note :deep(input[type='checkbox']) {
  margin-right: 0.5em;
  vertical-align: middle;
}
.note :deep(> :last-child > :last-child) {
  margin-bottom: 0;
}
</style>

<style>
/* Native checkboxes follow the theme too. */
[data-theme='dark'] .note input[type='checkbox'] {
  color-scheme: dark;
}
</style>
