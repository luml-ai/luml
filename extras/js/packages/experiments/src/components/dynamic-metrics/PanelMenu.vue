<template>
  <LuiPopover v-model:open="picker" align="end">
    <template #anchor>
      <span class="anchor">
        <LuiMenu :model="panelItems" align="end" :disabled="saving">
          <template #trigger>
            <LuiButton
              aria-label="Panel menu"
              severity="secondary"
              variant="text"
              :disabled="saving"
            >
              <template #icon><EllipsisVertical :size="14" /></template>
            </LuiButton>
          </template>
        </LuiMenu>
      </span>
    </template>
    <div class="picker">
      <LuiInput v-model="metricSearch" placeholder="Search metrics" size="small" fluid autofocus />
      <label v-for="name in candidates" :key="name" class="picker-row">
        <LuiCheckbox
          :disabled="saving"
          :model-value="layout.added[panel]?.includes(name) ?? false"
          @update:model-value="emit('toggleMetric', panel, name)"
        />
        {{ name }}
      </label>
    </div>
  </LuiPopover>
</template>

<script setup lang="ts">
import { computed, ref } from 'vue'
import { Check, EllipsisVertical } from '@lucide/vue'
import {
  LuiButton,
  LuiCheckbox,
  LuiInput,
  LuiMenu,
  LuiPopover,
  useToast,
  type MenuItem,
} from '@luml/lui'
import { simpleErrorToast } from '@/lib/data/toasts'
import { useDynamicMetricsStore } from '@/store/dynamic-metrics'
import type { PanelLayout } from '@/panels/layout'
import type { ExportFormat } from './dynamic-metrics.interface'

const props = defineProps<{
  panel: string
  layout: PanelLayout
  editable: boolean
  saving: boolean
  allowMetrics?: boolean
  exportChart?: (format: ExportFormat) => Promise<void>
}>()
const emit = defineEmits<{
  toggle: [field: 'hidden' | 'wide' | 'pinned' | 'log_scale', panel: string]
  toggleMetric: [panel: string, key: string]
}>()
const toast = useToast()
const metrics = useDynamicMetricsStore()
const picker = ref(false)
const metricSearch = ref('')
const candidates = computed(() => {
  const filter = metricSearch.value.trim().toLowerCase()
  return metrics.entries
    .map(({ key }) => key)
    .filter((key) => key !== props.panel && key.toLowerCase().includes(filter))
})

const panelItems = computed(() => {
  const items: MenuItem[] = []
  if (props.editable)
    items.push(
      {
        label: props.layout.pinned.includes(props.panel) ? 'Unpin' : 'Pin to top',
        command: () => emit('toggle', 'pinned', props.panel),
      },
      {
        label: props.layout.wide.includes(props.panel) ? 'Normal width' : 'Full width',
        command: () => emit('toggle', 'wide', props.panel),
      },
      { label: 'Hide', command: () => emit('toggle', 'hidden', props.panel) },
    )
  if (!props.exportChart) return items
  if (items.length) items.push({ separator: true })
  if (props.allowMetrics)
    items.push(
      {
        label: 'Log scale',
        icon: props.layout.log_scale.includes(props.panel) ? Check : undefined,
        command: () => emit('toggle', 'log_scale', props.panel),
      },
      {
        label: 'Add metric…',
        command: () => {
          metricSearch.value = ''
          picker.value = true
        },
      },
      { separator: true },
    )
  for (const format of ['png', 'svg', 'csv'] as const) {
    items.push({
      label: 'Export ' + format.toUpperCase(),
      command: async () => {
        try {
          await props.exportChart?.(format)
        } catch {
          toast.add(simpleErrorToast('Failed to export chart'))
        }
      },
    })
  }
  return items
})
</script>

<style scoped>
.anchor {
  display: inline-flex;
}
.picker-row {
  display: flex;
  align-items: center;
  gap: 8px;
  font-size: 14px;
}
.picker {
  display: flex;
  flex-direction: column;
  gap: 8px;
  min-width: 216px;
  max-width: min(420px, 80vw);
  max-height: 50vh;
  overflow: auto;
}
.picker-row {
  cursor: pointer;
  overflow-wrap: anywhere;
}
</style>
