<script setup lang="ts">
import { computed, defineAsyncComponent, ref } from 'vue'
import { dump } from 'js-yaml'
import { applyEdits, format } from 'jsonc-parser'
import LuiSelect from './LuiSelect.vue'
import LuiVirtualList from './LuiVirtualList.vue'
import { valueRows, type ValueFormat } from './value'

const MarkdownValue = defineAsyncComponent(() => import('./MarkdownValue.vue'))
const props = defineProps<{
  source: string
  initialType?: ValueFormat
  expanded?: boolean
  rawOnly?: boolean
}>()
const requested = ref<ValueFormat>(props.initialType ?? 'raw')
const parsed = computed(() => {
  if (props.rawOnly) return undefined
  try {
    return JSON.parse(props.source) as unknown
  } catch {
    return undefined
  }
})
const choices = computed(() => [
  { label: 'JSON', value: 'json', disabled: parsed.value === undefined },
  { label: 'YAML', value: 'yaml', disabled: props.rawOnly },
  { label: 'Markdown', value: 'markdown', disabled: props.rawOnly },
  { label: 'Raw', value: 'raw' },
])
const active = computed(() =>
  choices.value.some((item) => item.value === requested.value && !item.disabled)
    ? requested.value
    : 'raw',
)
const text = computed(() => {
  if (active.value === 'yaml') {
    return dump(parsed.value === undefined ? props.source : parsed.value, { lineWidth: 160 })
  }
  if (active.value === 'json') {
    // Format the source tokens so large integer IDs retain their exact digits.
    return applyEdits(
      props.source,
      format(props.source, undefined, { insertSpaces: true, tabSize: 2 }),
    )
  }
  return props.source
})
const rows = computed(() => valueRows(text.value))
</script>
<template>
  <div :class="{ expanded }">
    <div class="toolbar">
      <slot name="title" />
      <LuiSelect
        aria-label="Value format"
        :model-value="active"
        :options="choices"
        size="small"
        style="width: 120px"
        @update:model-value="requested = $event as ValueFormat"
      />
      <slot name="actions" />
    </div>
    <div class="content">
      <MarkdownValue v-if="active === 'markdown'" :source="source" />
      <LuiVirtualList
        v-else-if="expanded && active === 'raw'"
        :items="rows"
        :item-size="20"
        aria-label="Value lines"
      >
        <template #item="{ item }"
          ><div class="line">{{ item }}</div></template
        >
      </LuiVirtualList>
      <pre v-else-if="active !== 'raw'">{{ text }}</pre>
      <div v-else>{{ text }}</div>
    </div>
  </div>
</template>
<style scoped>
.toolbar {
  display: flex;
  align-items: center;
  flex-wrap: wrap;
  gap: 4px;
  margin-bottom: 18px;
  padding-bottom: 4px;
  border-bottom: 1px solid var(--p-divider-border-color);
}
.content {
  overflow: auto;
  font-size: 14px;
}
pre {
  margin: 0;
}
.expanded .toolbar {
  gap: 8px;
  margin-bottom: 12px;
  border: none;
}
.expanded .content {
  height: max(10rem, calc(100dvh - 17rem));
  border: 1px solid var(--p-content-border-color);
  border-radius: 8px;
}
.expanded pre,
.expanded .markdown-body {
  padding: 12px;
}
.line {
  padding: 0 12px;
  white-space: pre;
  font: 12px/20px monospace;
}
</style>
