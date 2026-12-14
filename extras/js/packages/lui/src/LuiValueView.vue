<script setup lang="ts">
import { computed, ref, toDisplayString } from 'vue'
import { Download } from '@lucide/vue'
import LuiButton from './LuiButton.vue'
import LuiCopyableValue from './LuiCopyableValue.vue'
import LuiDialog from './LuiDialog.vue'
import ValueDisplay from './ValueDisplay.vue'
import { safeEnd, type ValueFormat } from './value'

const props = defineProps<{ title: string; text: unknown; initialType?: ValueFormat }>()
const opened = ref(false)
const source = computed(() => (props.text === null ? 'null' : toDisplayString(props.text)))
const clipboard = computed(() =>
  typeof props.text === 'object' ? JSON.stringify(props.text) : String(props.text),
)
const large = computed(() => source.value.length > 2000)
const file = computed(() => new Blob([source.value], { type: 'text/plain;charset=utf-8' }))
const size = computed(() => {
  const bytes = file.value.size
  const unit = Math.min(3, Math.floor(Math.log2(bytes) / 10))
  return (bytes / 1024 ** unit).toFixed(1) + ' ' + ['B', 'KB', 'MB', 'GB'][unit]
})

function download(): void {
  const base = props.title.replace(/[^\w.-]+/g, '_').replace(/^_+|_+$/g, '') || 'value'
  const link = document.createElement('a')
  link.download = base + (typeof props.text === 'string' ? '.txt' : '.json')
  link.href = URL.createObjectURL(file.value)
  link.click()
  URL.revokeObjectURL(link.href)
}
</script>
<template>
  <div class="lui-value-view">
    <ValueDisplay v-if="!large" :source="source" :initial-type="initialType">
      <template #title
        ><h4>{{ title }}</h4></template
      >
      <template #actions>
        <LuiCopyableValue :value="clipboard" variant="icon" :icon-size="14" />
        <LuiButton severity="secondary" variant="text" aria-label="Download" @click="download">
          <template #icon><Download :size="14" /></template>
        </LuiButton>
      </template>
    </ValueDisplay>
    <template v-else>
      <div class="heading">
        <h4>{{ title }}</h4>
        <LuiCopyableValue :value="clipboard" variant="icon" :icon-size="14" />
      </div>
      <div class="preview">{{ source.slice(0, safeEnd(source, 2000)) }}</div>
      <div class="actions">
        <span class="size">First 2,000 characters of {{ size }}.</span>
        <LuiButton
          severity="secondary"
          variant="outlined"
          size="small"
          label="Show all"
          @click="opened = true"
        />
        <LuiButton severity="secondary" variant="outlined" size="small" @click="download">
          Download <Download :size="14" />
        </LuiButton>
      </div>
      <LuiDialog
        v-model:visible="opened"
        :header="title"
        dismissable-mask
        style="width: min(1200px, calc(100vw - 80px))"
      >
        <ValueDisplay
          v-if="opened"
          :source="source"
          :initial-type="initialType"
          expanded
          :raw-only="file.size >= 1024 * 1024"
        >
          <template #title
            ><span class="size">{{ size }}</span></template
          >
          <template #actions>
            <LuiCopyableValue :value="source" variant="outlined" :icon-size="14" />
            <LuiButton severity="secondary" variant="outlined" size="small" @click="download">
              Download <Download :size="14" />
            </LuiButton>
          </template>
        </ValueDisplay>
      </LuiDialog>
    </template>
  </div>
</template>
<style scoped>
.lui-value-view {
  min-width: 0;
  padding: 12px;
  border-radius: 8px;
  border: 1px solid var(--p-content-border-color);
  background: var(--p-content-background);
}
h4 {
  flex: 1;
  font-size: 16px;
  font-weight: 500;
  margin: 0;
  overflow: hidden;
  text-overflow: ellipsis;
  white-space: nowrap;
}
.heading,
.actions {
  display: flex;
  align-items: center;
  gap: 8px;
}
.heading {
  margin-bottom: 18px;
  padding-bottom: 4px;
  border-bottom: 1px solid var(--p-divider-border-color);
}
.preview {
  font-size: 14px;
  overflow: auto;
}
.actions {
  flex-wrap: wrap;
  margin-top: 12px;
}
.size {
  margin-right: auto;
  color: var(--p-text-muted-color);
  font-size: 12px;
}
</style>
