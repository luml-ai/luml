<template>
  <PreviewStates v-if="!notebook.cells" state="error" :error-message="notebook.error" />
  <div v-else class="notebook">
    <p v-if="!notebook.cells.length">No cells in this notebook</p>
    <section v-for="(cell, index) in notebook.cells" :key="index">
      <div v-if="cell.type === 'markdown'" class="markdown-body" v-html="cell.source" />
      <pre v-else-if="cell.type === 'raw'">{{ cell.source }}</pre>
      <template v-else>
        <div class="input">
          <span class="count">[{{ cell.count ?? ' ' }}]</span>
          <HighlightedSource
            :source="cell.source"
            :language="notebook.language"
            :file-name="`cell ${index + 1}`"
          />
        </div>
        <div v-for="(output, i) in cell.outputs" :key="i" class="output">
          <div v-if="output.type === 'html'" class="markdown-body" v-html="output.value" />
          <img v-else-if="output.type === 'image'" :src="output.value" alt="Cell output" />
          <p v-else-if="output.type === 'placeholder'">{{ output.value }}</p>
          <pre v-else :class="{ error: output.type === 'error' }">{{ output.value }}</pre>
        </div>
      </template>
    </section>
  </div>
</template>

<script setup lang="ts">
import { computed } from 'vue'
import DOMPurify from 'dompurify'
import { EXTENSION_LANGUAGES, getPreviewLanguage } from '../../utils/fileTypes'
import { renderMarkdown, sanitizeMarkup } from '../../utils/renderMarkdown'
import HighlightedSource from './HighlightedSource.vue'
import PreviewStates from './PreviewStates.vue'

const props = defineProps<{ textContent: string }>()

function record(value: unknown): Record<string, unknown> {
  if (!value || typeof value !== 'object' || Array.isArray(value)) throw new Error()
  return value as Record<string, unknown>
}

function text(value: unknown, separator = ''): string {
  if (typeof value === 'string') return value
  if (Array.isArray(value) && value.every((part) => typeof part === 'string'))
    return value.join(separator)
  throw new Error()
}

function outputPreview(value: unknown) {
  const output = record(value)
  if (output.output_type === 'stream' || output.output_type === 'error') {
    const error = output.output_type === 'error'
    const content = error ? text(output.traceback, '\n') : text(output.text)
    return {
      type: error ? 'error' : 'text',
      value: content.replace(/\u001b\[[0-9;]*m/g, ''),
    }
  }
  if (output.output_type !== 'display_data' && output.output_type !== 'execute_result')
    throw new Error()

  // A MIME bundle offers several representations of the same result.
  const data = record(output.data)
  if ('application/vnd.jupyter.widget-view+json' in data)
    return { type: 'placeholder', value: 'Interactive widget unavailable in preview' }
  if ('text/html' in data) return { type: 'html', value: sanitizeMarkup(text(data['text/html'])) }
  if ('text/markdown' in data)
    return { type: 'html', value: renderMarkdown(text(data['text/markdown'])) }
  if ('image/svg+xml' in data) {
    // Keep plot styles and references inside an isolated image.
    const svg = DOMPurify.sanitize(text(data['image/svg+xml']), {
      USE_PROFILES: { svg: true, svgFilters: true },
      ADD_TAGS: ['use'],
      RETURN_DOM_FRAGMENT: true,
    }).querySelector('svg')
    if (!svg) throw new Error()
    const drawing = new XMLSerializer().serializeToString(svg)
    return { type: 'image', value: 'data:image/svg+xml,' + encodeURIComponent(drawing) }
  }
  for (const mime of ['image/png', 'image/jpeg']) {
    if (mime in data) return { type: 'image', value: `data:${mime};base64,${text(data[mime])}` }
  }
  if ('application/json' in data)
    return { type: 'text', value: JSON.stringify(data['application/json'], null, 2) }
  if ('text/plain' in data) return { type: 'text', value: text(data['text/plain']) }
  return { type: 'placeholder', value: 'Unsupported output format' }
}

function cellPreview(value: unknown) {
  const cell = record(value)
  const source = text(cell.source)
  switch (cell.cell_type) {
    case 'markdown':
      return { type: 'markdown', source: renderMarkdown(source) } as const
    case 'raw':
      return { type: 'raw', source } as const
    case 'code': {
      const count = cell.execution_count
      if (count !== null && !Number.isInteger(count)) throw new Error()
      if (!Array.isArray(cell.outputs)) throw new Error()
      return { type: 'code', source, count, outputs: cell.outputs.map(outputPreview) } as const
    }
    default:
      throw new Error()
  }
}

const notebook = computed(() => {
  let parsed: unknown
  try {
    parsed = JSON.parse(props.textContent)
  } catch {
    return { error: 'Invalid notebook JSON' }
  }
  try {
    const data = record(parsed)
    if (!Number.isInteger(data.nbformat)) throw new Error()
    if (data.nbformat !== 4)
      return { error: 'Unsupported notebook format. Only version 4 is supported.' }
    if (!Array.isArray(data.cells)) throw new Error()
    const metadata = record(data.metadata ?? {})
    const info = record(metadata.language_info ?? {})
    const name = info.name ?? record(metadata.kernelspec ?? {}).language
    const language =
      getPreviewLanguage('cell' + (info.file_extension ?? '')) ??
      Object.values(EXTENSION_LANGUAGES).find((language) => language === name) ??
      'python'
    return { cells: data.cells.map(cellPreview), language }
  } catch {
    return { error: 'Invalid notebook structure' }
  }
})
</script>

<style scoped>
.notebook {
  padding: 1rem;
  font-size: 0.875rem;
  color: var(--p-text-color);
  border: 1px solid var(--p-content-border-color);
  border-radius: 8px;
}

section + section {
  margin-top: 1.25rem;
}

.input {
  display: flex;
  gap: 0.75rem;
  padding: 0.5rem;
  border-radius: 6px;
  background: var(--p-content-hover-background);
}

.count {
  padding-top: 4px;
  color: var(--p-text-muted-color);
  font-family: monospace;
  white-space: pre;
}

.highlighted-source {
  flex: 1;
  min-width: 0;
  overflow: auto;
}

.output {
  margin-top: 0.5rem;
  overflow: auto;
}

img {
  max-width: 100%;
}

pre {
  margin: 0;
  white-space: pre-wrap;
  overflow-wrap: anywhere;
}

.error {
  color: var(--p-red-500);
}

.markdown-body {
  background: transparent;
  color: inherit;
}

.markdown-body :deep(tr) {
  background-color: transparent !important;
}
</style>
