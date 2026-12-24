<template>
  <div class="flex flex-col gap-3 nowheel nodrag">
    <LineChartSettings v-if="view" :view="view" @change="saveSettings" />
    <section v-for="(section, index) in sections" :key="index" class="section">
      <header v-if="section.title || actionsOf(section, index).length" class="section-header">
        <span class="section-title">{{ section.title }}</span>
        <div class="section-actions">
          <Button
            v-if="clamped(section)"
            v-tooltip.top="'Expand'"
            variant="outlined"
            severity="secondary"
            class="section-action"
            aria-label="Expand"
            @click="onExpand"
          >
            <template #icon>
              <Maximize2 :size="14" />
            </template>
          </Button>
          <Button
            v-if="section.kind === 'lines'"
            aria-label="Panel menu"
            severity="secondary"
            variant="text"
            size="small"
            @click="openExport($event, index)"
          >
            <template #icon><EllipsisVertical :size="14" /></template>
          </Button>
          <CellChartFilter
            v-if="filterable(section)"
            v-model:hidden="hiddenBySection[index]"
            :metrics="metricsOf(section)"
          />
        </div>
      </header>
      <CellChart
        v-if="section.kind === 'lines' || section.kind === 'bars'"
        :ref="(chart) => (charts[index] = chart as InstanceType<typeof CellChart> | null)"
        :section="section"
        :hidden="hiddenBySection[index] ?? EMPTY"
        :smoothing="view?.smoothing"
        :by-time="view?.xAxis === 'time'"
      />
      <CellKeyValueBlock
        v-else-if="section.kind === 'kv'"
        :entries="section.entries"
        :limit="clamped(section) ? COMPACT_KV_ROWS : null"
      />
      <CellTableBlock
        v-else-if="section.kind === 'table'"
        :block="section.block"
        :slug="slug"
        :output="output"
      />
      <CellPlotImage v-else-if="section.kind === 'image'" :block="section.block" />
      <CellMarkdownBlock v-else-if="section.kind === 'markdown'" :block="section.block" />
      <CellFileBlock v-else :block="section.block" />
    </section>
    <Menu ref="exportMenu" :model="exportItems" popup />
    <p v-if="truncated" class="text-sm text-muted-color">Preview truncated.</p>
  </div>
</template>

<script setup lang="ts">
import type { CellPreviewBlocksProps } from './preview.interface'
import type { PreviewSection } from './preview.helpers'
import { computed, ref, watch } from 'vue'
import { useEventBus } from '@vueuse/core'
import { LineChartSettings, openView, saveView, type PanelView } from '@luml/experiments'
import { Button, Menu, useToast } from 'primevue'
import { EllipsisVertical, Maximize2 } from '@lucide/vue'
import { errorToast } from '@/toasts'
import { useFlowStore } from '@/store/flow'
import { chartColor } from '@/plotly/plotly.const'
import { COMPACT_KV_ROWS, hasChart, previewSections } from './preview.helpers'
import CellChart from './CellChart.vue'
import CellChartFilter from './CellChartFilter.vue'
import CellTableBlock from './CellTableBlock.vue'
import CellPlotImage from './CellPlotImage.vue'
import CellMarkdownBlock from './CellMarkdownBlock.vue'
import CellKeyValueBlock from './CellKeyValueBlock.vue'
import CellFileBlock from './CellFileBlock.vue'

const props = defineProps<CellPreviewBlocksProps>()

const flowStore = useFlowStore()

const toast = useToast()
const charts: Record<number, InstanceType<typeof CellChart> | null> = {}
const exportMenu = ref<InstanceType<typeof Menu>>()
let selected = 0

function openExport(event: Event, index: number) {
  selected = index
  exportMenu.value?.toggle(event)
}

const exportItems = (['png', 'svg', 'csv'] as const).map((format) => ({
  label: 'Export ' + format.toUpperCase(),
  command: async () => {
    try {
      await charts[selected]?.exportChart(format)
    } catch (error) {
      toast.add(errorToast(error, 'Failed to export chart'))
    }
  },
}))

const EMPTY = new Set<number>()

const sections = computed(() => previewSections(props.blocks))
const withChart = computed(() => hasChart(sections.value))

const viewName = computed(() => props.tracker?.group || flowStore.currentFlow || 'Notebook')
const viewKey = computed(() => {
  if (!sections.value.some((section) => section.kind === 'lines')) return
  // Standalone copies and deleted experiments can have no tracker group ID.
  return 'luml.experiments.view.' + (props.tracker?.group_id || 'notebook.' + viewName.value)
})
const view = ref<PanelView>()
watch(viewKey, (key) => (view.value = key ? openView(key) : undefined), { immediate: true })

const settings = useEventBus<string, PanelView>('notebook-chart-settings')
settings.on((key, updated) => {
  if (key === viewKey.value) view.value = updated
})

function saveSettings(change: Pick<PanelView, 'smoothing' | 'xAxis'>) {
  const key = viewKey.value
  if (!key || !view.value) return
  const updated = { ...view.value, ...change }
  for (const notice of saveView(key, viewName.value, updated)) toast.add({ ...notice, life: 5000 })
  settings.emit(key, updated)
}

const hiddenBySection = ref<Record<number, Set<number>>>({})
watch(
  () => props.blocks,
  () => {
    hiddenBySection.value = Object.fromEntries(
      sections.value.map((_, index) => [index, new Set<number>()]),
    )
  },
  { immediate: true },
)

function metricsOf(section: PreviewSection) {
  if (section.kind === 'lines') {
    return section.series.map((series, index) => ({ name: series.name, color: chartColor(index) }))
  }
  if (section.kind === 'bars') {
    return section.entries.map(([name], index) => ({ name, color: chartColor(index) }))
  }
  return []
}

function filterable(section: PreviewSection): boolean {
  return metricsOf(section).length > 1
}

function clamped(section: PreviewSection): boolean {
  return (
    !!props.compact &&
    withChart.value &&
    section.kind === 'kv' &&
    section.entries.length > COMPACT_KV_ROWS
  )
}

function actionsOf(section: PreviewSection, index: number): string[] {
  const actions: string[] = []
  if (clamped(section)) actions.push(`expand-${index}`)
  if (section.kind === 'lines') actions.push(`export-${index}`)
  if (filterable(section)) actions.push(`filter-${index}`)
  return actions
}

function onExpand() {
  if (props.slug) flowStore.setExpandedCellId(props.slug)
}
</script>

<style scoped>
@reference "@/assets/css/index.css";

.section {
  @apply flex flex-col gap-2;
}
.section-header {
  @apply flex items-center justify-between gap-2 min-h-8;
}
.section-title {
  @apply text-sm font-medium truncate;
}
.section-actions {
  @apply flex items-center gap-1 shrink-0;
}
:deep(.section-action) {
  @apply w-8 h-8 p-0;
}
</style>
