<template>
  <UiCard class="panel" :class="{ 'panel--wide': panel.wide }">
    <template #header-left>
      <div class="header-left">
        <h3 v-tooltip.top="title" class="title">{{ title }}</h3>
        <Tag v-if="panel.kind === 'chart' && panel.logScale" value="log scale" severity="secondary" class="scale-tag" />
        <!-- PlotStatusIcons.vue in luml: long runs are drawn from averages; a failed read keeps the chart. -->
        <CircleAlert
          v-if="aggregationTooltip"
          v-tooltip="aggregationTooltip"
          :size="14"
          color="var(--p-badge-warn-background)"
          class="status-icon"
        />
        <TriangleAlert
          v-if="errorTooltip"
          v-tooltip="errorTooltip"
          :size="14"
          color="var(--p-message-error-color)"
          class="status-icon"
        />
      </div>
    </template>
    <template #header-right>
      <div class="actions">
        <SelectButton
          v-if="mediaView"
          :model-value="VIEW_LABELS[mediaView]"
          :options="Object.values(VIEW_LABELS)"
          :allow-empty="false"
          size="small"
        />
        <div class="menu-anchor">
          <Button severity="secondary" variant="text" aria-label="Panel menu" @click="menuOpen = !menuOpen">
            <template #icon>
              <EllipsisVertical :size="14" />
            </template>
          </Button>
          <div v-if="menuOpen" class="menu">
            <Menu :model="menuItems">
              <template #item="{ item }">
                <a class="menu-item">
                  <span>{{ item.label }}</span>
                  <Check v-if="item.checked" :size="14" />
                </a>
              </template>
            </Menu>
          </div>
          <div v-else-if="panel.kind === 'chart' && panel.addOpen" class="menu add-metric">
            <InputText placeholder="Search metrics" size="small" fluid />
            <label v-for="name in otherMetrics" :key="name" class="add-metric-row">
              <Checkbox :model-value="addedNames.includes(name)" binary />
              {{ name }}
            </label>
          </div>
        </div>
        <Button severity="secondary" variant="text" aria-label="Maximize">
          <template #icon>
            <Maximize2 :size="14" />
          </template>
        </Button>
      </div>
    </template>
    <PanelBody :panel="panel" :models-info="modelsInfo" :chart-settings="chartSettings" :checkpoints="checkpoints" :rerun-of="rerunOf" />
  </UiCard>
</template>

<script setup lang="ts">
import { computed, ref } from 'vue'
import { Check, CircleAlert, EllipsisVertical, Maximize2, TriangleAlert } from 'lucide-vue-next'
import { Button, Checkbox, InputText, Menu, SelectButton, Tag } from '@/ui'
import UiCard from '@/components/UiCard/UiCard.vue'
import type { ModelsInfo } from '@/blocks/DynamicMetrics/DynamicMetrics.vue'
import PanelBody from './PanelBody.vue'
import type { ChartSettings, MediaView, Panel } from './panels'

type Props = {
  panel: Panel
  modelsInfo: ModelsInfo
  chartSettings?: ChartSettings
  /** Names of the line-chart metrics of the experiment, for "Add metric". */
  metricNames?: string[]
  /** Steps that have a checkpoint. */
  checkpoints?: number[]
  /** A re-run: the experiment and the step its copied points come from. */
  rerunOf?: { name: string; step: number }
  /** The automatic order is shown as a temporary view: the menu keeps only the export. */
  layoutLocked?: boolean
}

const props = withDefaults(defineProps<Props>(), {
  chartSettings: undefined,
  metricNames: () => [],
  checkpoints: () => [],
  layoutLocked: false,
  rerunOf: undefined,
})

// The ⋮ button toggles its menu, as in the app; a story can show it open from the start.
const menuOpen = ref(Boolean(props.panel.menuOpen))

const addedNames = computed(() => (props.panel.kind === 'chart' ? (props.panel.added ?? []).map((metric) => metric.name) : []))
const title = computed(() => [props.panel.name, ...addedNames.value].join(', '))
const otherMetrics = computed(() => props.metricNames.filter((name) => name !== props.panel.name))

const aggregationTooltip = computed(() => {
  if (props.panel.kind === 'distribution' && props.panel.shownEvery) {
    return `Showing every ${props.panel.shownEvery}th logged step. Zoom in to see all of them.`
  }
  const steps = props.panel.kind === 'chart' ? props.panel.aggregationSteps : undefined
  return steps && steps > 1
    ? `Each point is an average over up to ${steps.toLocaleString('en-US')} steps. Zoom in to see more detail.`
    : null
})
const errorTooltip = computed(() =>
  props.panel.kind === 'chart' && props.panel.error ? `Some data could not be loaded. ${props.panel.error}` : null,
)

const VIEW_LABELS: Record<MediaView, string> = { step: 'Step', grid: 'Grid', compare: 'Compare' }

const mediaView = computed<MediaView | null>(() => {
  const panel = props.panel
  return panel.kind === 'image' || panel.kind === 'audio' || panel.kind === 'video' ? (panel.view ?? 'step') : null
})

// product:PROP-005 B-30: pin, width and hide; no drag, no free resize. Line charts also get
// the scale and "Add metric" (B-34, B-35); charts and distributions the export (B-36).
const menuItems = computed(() => {
  const panel = props.panel
  const items: { label?: string; separator?: boolean; checked?: boolean }[] = []
  if (!props.layoutLocked) {
    items.push({ label: panel.pinned ? 'Unpin' : 'Pin to top' }, { label: panel.wide ? 'Normal width' : 'Full width' }, { label: 'Hide' })
    if (panel.kind === 'chart') {
      items.push({ separator: true }, { label: 'Log scale', checked: panel.logScale }, { label: 'Add metric…' })
    }
  }
  if (panel.kind === 'chart' || panel.kind === 'distribution') {
    if (items.length) items.push({ separator: true })
    items.push({ label: 'Export PNG' }, { label: 'Export SVG' }, { label: 'Export CSV' })
  }
  return items
})
</script>

<style scoped>
.panel {
  min-height: 300px;
  min-width: 0;
}
.panel--wide {
  grid-column: 1 / -1;
}
.header-left {
  display: flex;
  align-items: center;
  gap: 8px;
  min-width: 0;
}
.scale-tag,
.status-icon {
  flex-shrink: 0;
}
.title {
  font-size: 20px;
  line-height: 39px;
  overflow: hidden;
  text-overflow: ellipsis;
  white-space: nowrap;
  min-width: 0;
}
.actions {
  display: flex;
  align-items: center;
  gap: 4px;
  flex-shrink: 0;
}
.menu-anchor {
  position: relative;
}
.menu-item {
  display: flex;
  align-items: center;
  justify-content: space-between;
  gap: 16px;
  padding: 6px 12px;
  cursor: pointer;
}
.add-metric {
  display: flex;
  flex-direction: column;
  gap: 8px;
  min-width: 240px;
  padding: 12px;
  border: 1px solid var(--p-content-border-color);
  border-radius: 8px;
  background-color: var(--p-card-background);
  box-shadow: var(--card-shadow);
}
.add-metric-row {
  display: flex;
  align-items: center;
  gap: 8px;
  font-size: 14px;
  cursor: pointer;
}
.menu {
  position: absolute;
  top: calc(100% + 4px);
  right: 0;
  z-index: 2;
  white-space: nowrap;
}
</style>
