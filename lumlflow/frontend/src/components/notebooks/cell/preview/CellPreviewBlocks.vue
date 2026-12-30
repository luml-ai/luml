<template>
  <div class="flex flex-col gap-3 nowheel nodrag" :class="{ 'flex-1 min-h-0': fill }">
    <LineChartSettings v-if="view && hasLines" :view="view" @change="saveSettings" />
    <section
      v-for="(section, index) in sections"
      :key="section.kind === 'panel' ? section.block.block + ':' + section.block.key : index"
      class="section"
      :class="{ 'flex-1': fill && section.kind === 'table' }"
    >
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
            @click="openExport($event, charts[index]?.exportChart)"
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
      <template v-if="section.kind === 'panel'">
        <MediaPanel
          v-if="section.block.block === 'media'"
          inline
          :name="section.block.key"
          :runs="media.get(section.block.key) ?? noMedia"
          :models-info="modelsInfo"
          :settings="view?.media?.[section.block.key]"
          :steps="linkedSteps"
          :unavailable="panelMessage"
          v-model:step="step"
          @steps="updateSteps(section.block.key, $event)"
          @settings="saveSettings({ media: { ...view?.media, [section.block.key]: $event } })"
        />
        <DistributionPanel
          v-else
          inline
          :name="section.block.key"
          :model-ids="modelIds"
          :models-info="modelsInfo"
          :unavailable="panelMessage"
          :rerun="catalog?.rerun"
        >
          <template #actions="{ exportChart }">
            <Button
              aria-label="Panel menu"
              severity="secondary"
              variant="text"
              size="small"
              :disabled="!!panelMessage"
              @click="openExport($event, exportChart)"
            >
              <template #icon><EllipsisVertical :size="14" /></template>
            </Button>
          </template>
        </DistributionPanel>
      </template>
      <CellChart
        v-else-if="section.kind === 'lines' || section.kind === 'bars'"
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
        :fill="fill"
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
import { computed, provide, ref, toRef, watch } from 'vue'
import { useEventBus } from '@vueuse/core'
import {
  DistributionPanel,
  ExperimentSnapshotApiProvider,
  LineChartSettings,
  MediaPanel,
  openView,
  PanelProviderKey,
  provideTheme,
  saveView,
  useMediaSteps,
  type MediaKind,
  type PanelView,
} from '@luml/experiments'
import { Button, Menu, useToast } from 'primevue'
import { EllipsisVertical, Maximize2 } from '@lucide/vue'
import { apiService } from '@/api/api.service'
import { useThemeStore } from '@/store/theme'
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
let selected: ((format: 'png' | 'svg' | 'csv') => Promise<void>) | undefined

function openExport(event: Event, exportChart: typeof selected) {
  selected = exportChart
  exportMenu.value?.toggle(event)
}

const exportItems = (['png', 'svg', 'csv'] as const).map((format) => ({
  label: 'Export ' + format.toUpperCase(),
  command: async () => {
    try {
      await selected?.(format)
    } catch (error) {
      toast.add(errorToast(error, 'Failed to export chart'))
    }
  },
}))

const EMPTY = new Set<number>()

const sections = computed(() => previewSections(props.blocks))
const withChart = computed(() => hasChart(sections.value))

provideTheme(toRef(useThemeStore(), 'theme'))
provide(PanelProviderKey, new ExperimentSnapshotApiProvider(apiService))
const modelIds = computed(() =>
  props.catalog && props.experimentId && !props.unavailable ? [props.experimentId] : [],
)
const modelsInfo = computed(() =>
  props.experimentId
    ? {
        [props.experimentId]: { name: props.slug ?? props.experimentId, color: chartColor(0) },
      }
    : {},
)
const panelMessage = computed(() => props.unavailable ?? (!props.catalog ? 'Loading…' : undefined))
const noMedia = new Map<string, MediaKind>()
const media = computed(() => {
  const runs = new Map<string, Map<string, MediaKind>>()
  const id = modelIds.value[0]
  if (id) {
    for (const { key, kind } of props.catalog?.media ?? []) runs.set(key, new Map([[id, kind]]))
  }
  return runs
})
const { step, linkedSteps, updateSteps } = useMediaSteps()

const hasLines = computed(() => sections.value.some((section) => section.kind === 'lines'))
const viewName = computed(() => props.tracker?.group || flowStore.currentFlow || 'Notebook')
const viewKey = computed(() => {
  if (
    !hasLines.value &&
    !sections.value.some((section) => section.kind === 'panel' && section.block.block === 'media')
  )
    return
  // Standalone copies and deleted experiments can have no tracker group ID.
  return 'luml.experiments.view.' + (props.tracker?.group_id || 'notebook.' + viewName.value)
})
const view = ref<PanelView>()
watch(viewKey, (key) => (view.value = key ? openView(key) : undefined), { immediate: true })

const settings = useEventBus<string, PanelView>('notebook-chart-settings')
settings.on((key, updated) => {
  if (key === viewKey.value) view.value = updated
})

function saveSettings(change: Pick<PanelView, 'smoothing' | 'xAxis' | 'media'>) {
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
