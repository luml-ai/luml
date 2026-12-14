<template>
  <div class="lui-code-view" :style="{ '--p-code-max-height': maxHeight }">
    <div ref="host" />
    <pre v-if="!ready">{{ model }}</pre>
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
  { readonly: false, ariaLabel: 'code editor', language: 'python' },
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
}
.lui-code-view pre {
  max-height: var(--p-code-max-height);
  font: 0.875rem/1.625 var(--p-font-family-mono);
  border-radius: var(--p-border-radius-lg);
  background: var(--p-code-background);
  padding: 0.75rem;
  overflow: auto;
  margin: 0;
}
</style>
