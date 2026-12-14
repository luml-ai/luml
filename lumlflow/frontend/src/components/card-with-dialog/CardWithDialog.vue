<template>
  <button type="button" class="flow-card group cursor-pointer text-left" @click="visible = true">
    <span class="card-title flex items-center gap-2">
      <component :is="icon" :size="16" color="var(--p-primary-color)" />
      <span class="transition-colors duration-200 group-hover:text-primary">{{ title }}</span>
    </span>
    <span class="text-muted-color leading-6">{{ description }}</span>
  </button>
  <LuiDialog
    v-model:visible="visible"
    :header="title"
    style="max-width: calc(100vw - 32px); width: 938px; height: calc(100vh - 115px)"
  >
    <div v-html="html" class="markdown-body"></div>
  </LuiDialog>
</template>

<script setup lang="ts">
import type { LucideIcon } from '@lucide/vue'
import { LuiDialog } from '@luml/lui'
import { computedAsync } from '@vueuse/core'
import { ref } from 'vue'
import 'github-markdown-css/github-markdown.css'

interface Props {
  title: string
  description: string
  icon: LucideIcon
  content: string
}

const props = defineProps<Props>()

const visible = ref(false)

const html = computedAsync(
  async () => {
    const source = props.content
    const [{ marked }, { default: DOMPurify }] = await Promise.all([
      import('marked'),
      import('dompurify'),
    ])
    return DOMPurify.sanitize(marked.parse(source, { async: false }))
  },
  '',
  { lazy: true },
)
</script>

<style scoped>
.card-title {
  font-size: var(--p-card-title-font-size);
  font-weight: var(--p-card-title-font-weight);
}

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

<style>
.markdown-body pre,
.markdown-body code {
  background-color: var(--p-inputnumber-button-hover-background) !important;
  color: var(--p-text-color) !important;
}
</style>
