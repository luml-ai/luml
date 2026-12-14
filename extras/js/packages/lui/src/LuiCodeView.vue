<template>
  <div class="lui-code-view" :style="{ '--ui-code-max-height': maxHeight }">
    <div ref="host" />
    <pre v-if="!ready" :style="{ maxHeight }">{{ model }}</pre>
  </div>
</template>

<script setup lang="ts">
import { onBeforeUnmount, onMounted, ref, watch } from 'vue'
import type { CodeLanguage, mountCodeEditor } from './codeEditor'

const props = withDefaults(
  defineProps<{
    readonly?: boolean
    maxHeight?: string
    ariaLabel?: string
    language?: CodeLanguage | null
  }>(),
  { readonly: false, maxHeight: '18rem', ariaLabel: 'code editor', language: 'python' },
)

const model = defineModel<string>({ required: true })

const host = ref<HTMLElement | null>(null)
let editor: ReturnType<typeof mountCodeEditor> | undefined
const ready = ref(false)

onMounted(async () => {
  const { mountCodeEditor } = await import('./codeEditor')
  if (!host.value) return
  editor = mountCodeEditor({
    parent: host.value,
    doc: model.value,
    readonly: props.readonly,
    ariaLabel: props.ariaLabel,
    language: props.language,
    onChange: (source: string) => {
      model.value = source
    },
  })
  ready.value = true
})

onBeforeUnmount(() => {
  editor?.destroy()
})

watch(model, (source) => editor?.setSource(source))
watch(
  () => props.language,
  (language) => editor?.setLanguage(language),
)
watch(
  () => props.readonly,
  (locked) => editor?.setReadonly(locked),
)
</script>

<style scoped>
.lui-code-view {
  min-width: 0;
  --ui-code-font: var(--font-mono, ui-monospace, SFMono-Regular, Menlo, monospace);
  --ui-code-bg: var(--p-surface-50, #f8fafc);
  --ui-code-border: var(--p-surface-200, #e2e8f0);
  --ui-code-fg: var(--p-text-color, #334155);
  --ui-code-gutter: var(--p-text-muted-color, #64748b);
  --ui-code-comment: var(--p-text-muted-color, #64748b);
  --ui-code-accent: var(--p-primary-color, #2673fd);
  --ui-code-active: #0f172a0a;
  --ui-code-selection: #2673fd2e;
  --ui-code-bracket: #2673fd33;
  --ui-code-keyword: #7c3aed;
  --ui-code-string: #047857;
  --ui-code-number: #b45309;
  --ui-code-function: #2563eb;
  --ui-code-type: #0e7490;
  --ui-code-property: #0f766e;
  --ui-code-builtin: #c2410c;
  --ui-code-meta: #a16207;
  --ui-code-punct: #64748b;
  --ui-code-invalid: #dc2626;
}

[data-theme='dark'] .lui-code-view {
  --ui-code-bg: var(--p-surface-800, #27272a);
  --ui-code-border: var(--p-surface-700, #3f3f46);
  --ui-code-active: #ffffff0d;
  --ui-code-selection: #60a5fa3d;
  --ui-code-bracket: #60a5fa40;
  --ui-code-keyword: #c4b5fd;
  --ui-code-string: #6ee7b7;
  --ui-code-number: #fcd34d;
  --ui-code-function: #93c5fd;
  --ui-code-type: #67e8f9;
  --ui-code-property: #5eead4;
  --ui-code-builtin: #fdba74;
  --ui-code-meta: #fcd34d;
  --ui-code-punct: #a1a1aa;
  --ui-code-invalid: #fca5a5;
}
.lui-code-view pre {
  font: 0.875rem/1.625 var(--ui-code-font);
  border-radius: var(--p-border-radius-lg);
  background: var(--ui-code-bg);
  padding: 0.75rem;
  overflow: auto;
  margin: 0;
}
</style>
