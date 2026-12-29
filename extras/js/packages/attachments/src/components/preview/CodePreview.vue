<template>
  <LuiSegmentedControl
    v-if="formattedLabel && !parseFailed"
    v-model="viewMode"
    :options="[formattedLabel, 'Raw'].map((value) => ({ label: value, value }))"
    size="small"
    aria-label="Preview mode"
    class="view-toggle"
  />
  <div v-if="parseFailed" class="parse-status" role="status">Raw · Can't parse</div>
  <div class="content-code">
    <MarkdownPreview v-if="viewMode === 'Rendered'" :source="textContent" />
    <LuiCodeView
      v-else-if="language || getFileType(fileName) === 'code'"
      :key="fileName"
      :model-value="viewMode === 'Pretty' ? (prettyText ?? textContent) : textContent"
      :language="language ?? null"
      :aria-label="`Contents of ${fileName}`"
      readonly
      max-height="none"
      class="source"
    />
    <pre v-else><code>{{ textContent }}</code></pre>
  </div>
</template>

<script setup lang="ts">
import { computed, defineAsyncComponent, ref, watch } from 'vue'
import { LuiCodeView, LuiSegmentedControl, markdownStates } from '@luml/lui'

import type { CodePreviewProps } from '../../interfaces/interfaces'
import { getFileType, getPreviewLanguage } from '../../utils/fileTypes'
import { prettySource } from '../../utils/prettySource'

const MarkdownPreview = defineAsyncComponent({
  loader: () => import('./MarkdownPreview.vue'),
  ...markdownStates,
})

const props = defineProps<CodePreviewProps>()
const language = computed(() => getPreviewLanguage(props.fileName))
const formattedLabel = computed(() => {
  if (language.value === 'markdown') return 'Rendered'
  if (language.value === 'json' || language.value === 'yaml') return 'Pretty'
  return undefined
})
const prettyText = computed(() => {
  if (language.value !== 'json' && language.value !== 'yaml') return undefined
  try {
    return prettySource(props.textContent, language.value)
  } catch {
    return undefined
  }
})
const parseFailed = computed(
  () => formattedLabel.value === 'Pretty' && prettyText.value === undefined,
)
const rawSelected = ref(false)
watch(
  () => props.fileName,
  () => {
    rawSelected.value = false
  },
)
const viewMode = computed({
  get: () => (rawSelected.value || parseFailed.value ? 'Raw' : (formattedLabel.value ?? 'Raw')),
  set: (value) => {
    rawSelected.value = value === 'Raw'
  },
})
</script>

<style scoped>
.view-toggle,
.parse-status {
  align-self: flex-start;
  margin-bottom: 0.5rem;
}

.parse-status {
  color: var(--p-text-muted-color);
  font-size: 0.875rem;
}

.content-code {
  flex: 1;
  min-height: 0;
  overflow: auto;
  line-height: 1.5;
  font-size: 14px;
  color: var(--p-text-color);
  padding: 12px;
  border-radius: 8px;
  border: 1px solid var(--p-content-border-color);
  background-color: var(--p-content-background);
}

.content-code pre {
  margin: 0;
  font-family: var(--font-mono, ui-monospace, SFMono-Regular, Menlo, monospace);
  white-space: pre-wrap;
  overflow-wrap: anywhere;
}

.content-code .source {
  --ui-code-bg: var(--p-content-background);
  --ui-code-border: transparent;
}
</style>
