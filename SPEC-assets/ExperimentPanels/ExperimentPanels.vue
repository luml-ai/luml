<template>
  <div class="panels">
    <div class="toolbar">
      <IconField>
        <InputIcon>
          <Search :size="12" />
        </InputIcon>
        <InputText :model-value="query" placeholder="Search panels" size="small" />
      </IconField>
      <div v-if="metricNames.length" class="chart-settings">
        <span class="setting-label">X axis</span>
        <Select :model-value="X_AXIS_LABELS[chart.xAxis]" :options="Object.values(X_AXIS_LABELS)" size="small" />
        <span class="setting-label">Smoothing</span>
        <Slider :model-value="chart.smoothing * 100" :min="0" :max="99" class="smoothing-track" />
        <span class="setting-value">{{ chart.smoothing }}</span>
      </div>
      <div class="toolbar-actions">
        <!-- product:PROP-005 B-62: the checkpoints of the experiment; the same steps are marked on the charts. -->
        <div v-if="checkpoints.length" class="hidden-anchor">
          <Button
            :label="`Checkpoints · ${checkpoints.length}`"
            severity="secondary"
            variant="text"
            size="small"
            @click="checkpointsShown = !checkpointsShown"
          >
            <template #icon>
              <Flag :size="14" />
            </template>
          </Button>
          <ul v-if="checkpointsShown" class="hidden-list checkpoint-list">
            <li v-for="checkpoint in checkpoints" :key="checkpoint.step" class="checkpoint-row">
              <span class="checkpoint-step">Step {{ checkpoint.step.toLocaleString('en-US') }}</span>
              <span class="checkpoint-meta">
                {{ checkpoint.missing ? 'File not found' : `${checkpoint.size} · saved ${checkpoint.savedAt}` }}
              </span>
              <span class="checkpoint-path">{{ checkpoint.path }}</span>
              <span v-for="rerun in checkpoint.reruns ?? []" :key="rerun" class="checkpoint-rerun">
                Re-run: <a href="#" class="checkpoint-link">{{ rerun }}</a>
              </span>
            </li>
            <!-- product:PROP-005 B-63: Flow keeps where the file lies, not the file. -->
            <li class="checkpoint-note">Flow keeps where each file is, not a copy of it.</li>
          </ul>
        </div>
        <div v-if="hidden.length" class="hidden-anchor">
          <Button :label="`Hidden · ${hidden.length}`" severity="secondary" variant="text" size="small">
            <template #icon>
              <EyeOff :size="14" />
            </template>
          </Button>
          <ul v-if="hiddenOpen" class="hidden-list">
            <li v-for="panel in hidden" :key="panel.name" class="hidden-row">
              <span>{{ panel.name }}</span>
              <Button label="Show" severity="secondary" variant="text" size="small" />
            </li>
          </ul>
        </div>
        <!-- The layout is the group's (product:PROP-005 B-28) or the experiment's own: the button
             says whose it is, and its menu switches between the two and resets it. -->
        <div v-if="layoutItems.length" class="hidden-anchor">
          <Button
            :label="layoutLabel"
            severity="secondary"
            variant="text"
            size="small"
            @click="layoutMenuShown = !layoutMenuShown"
          />
          <div v-if="layoutMenuShown" class="layout-menu">
            <Menu :model="layoutItems">
              <template #item="{ item }">
                <a class="layout-menu-item">{{ item.label }}</a>
              </template>
            </Menu>
          </div>
        </div>
      </div>
    </div>

    <section v-for="section in sections" :key="section.title" class="section">
      <button type="button" class="section-header" :aria-expanded="!isFolded(section.title)">
        <component :is="isFolded(section.title) ? ChevronRight : ChevronDown" :size="16" />
        <Pin v-if="section.kind === 'pinned'" :size="14" />
        <span class="section-title" :class="{ 'section-title--own': section.kind !== 'prefix' }">{{ section.title }}</span>
        <span class="section-count">{{ section.panels.length }}</span>
      </button>
      <div v-if="!isFolded(section.title)" class="grid">
        <PanelCard
          v-for="panel in section.panels"
          :key="panel.name"
          :panel="panel"
          :models-info="modelsInfo"
          :chart-settings="chart"
          :metric-names="metricNames"
          :checkpoints="checkpointSteps"
          :layout-locked="automaticOrder"
          :rerun-of="rerunOf"
        />
      </div>
      <!-- product:PROP-005 B-47: a section loads 50 panels at a time, once it is unfolded. -->
      <Button
        v-if="!isFolded(section.title) && more[section.title]"
        :label="`Show ${Math.min(PAGE, more[section.title]!)} more · ${more[section.title]} left`"
        severity="secondary"
        variant="outlined"
        size="small"
        class="show-more"
      />
    </section>

    <!-- A search also finds hidden panels, so a hidden metric does not look like one never logged. -->
    <section v-if="hiddenFound.length" class="section">
      <span class="section-header section-header--static">
        <EyeOff :size="14" />
        <span class="section-title section-title--own">Hidden</span>
        <span class="section-count">{{ hiddenFound.length }}</span>
      </span>
      <ul class="hidden-found">
        <li v-for="panel in hiddenFound" :key="panel.name" class="hidden-row">
          <span>{{ panel.name }}</span>
          <Button label="Show" severity="secondary" variant="text" size="small" />
        </li>
      </ul>
    </section>

    <p v-if="sections.length === 0 && hiddenFound.length === 0" class="empty-message">No panels match the search.</p>

    <LumlflowConfirmDialog
      v-if="resetConfirmOpen"
      header="Reset the layout?"
      :message="`Pinned, hidden and full-width panels, log scales and metrics added to charts go back to the automatic layout${resetScope}.`"
      :accept-props="{ label: 'Reset layout' }"
      :reject-props="{ label: 'Cancel', severity: 'secondary', variant: 'outlined' }"
    />
    <LumlflowConfirmDialog
      v-if="backConfirmOpen"
      header="Go back to the group layout?"
      :message="`This experiment's own layout is removed. It shows the layout of ${groupName} again.`"
      :accept-props="{ label: 'Back to group layout' }"
      :reject-props="{ label: 'Cancel', severity: 'secondary', variant: 'outlined' }"
    />
    <!-- What the browser's storage and a link to a view tell the person. -->
    <ToastShowcase v-if="notices.length" :messages="notices" />
  </div>
</template>

<script setup lang="ts">
import { computed, ref } from 'vue'
import { ChevronDown, ChevronRight, EyeOff, Flag, Pin, Search } from 'lucide-vue-next'
import { Button, IconField, InputIcon, InputText, Menu, Select, Slider } from '@/ui'
import LumlflowConfirmDialog from '@/ui/LumlflowConfirmDialog.vue'
import type { ModelsInfo } from '@/blocks/DynamicMetrics/DynamicMetrics.vue'
import ToastShowcase, { type ToastExample } from '@/components/Toast/ToastShowcase.vue'
import PanelCard from './PanelCard.vue'
import { DEFAULT_CHART_SETTINGS, hiddenMatches, panelSections, type Checkpoint, type ChartSettings, type Panel, type XAxis } from './panels'

type Props = {
  panels: Panel[]
  modelsInfo: ModelsInfo
  /** Section titles shown folded. */
  folded?: string[]
  query?: string
  /** Shows the list of hidden panels open. */
  hiddenOpen?: boolean
  /** Smoothing and the X axis of every line chart (product:PROP-005 B-34). */
  chart?: ChartSettings
  /** The experiment group whose layout this is; none in a comparison across groups (product:PROP-005 B-41). */
  groupName?: string
  /**
   * Whether the experiment has its own layout instead of its group's. Left out where an
   * experiment can't have one: a comparison.
   */
  ownLayout?: boolean
  /**
   * The temporary view "Show automatic order" turns on: every panel in the automatic order,
   * the saved layout untouched. Pass `panels` with nothing arranged.
   */
  automaticOrder?: boolean
  /** Messages shown as toasts: a cleared layout, a layout that was not saved, a link. */
  notices?: ToastExample[]
  /** Shows the layout menu open. */
  layoutMenuOpen?: boolean
  /** Shows the confirmation "Reset layout" asks for. */
  resetConfirmOpen?: boolean
  /** Shows the confirmation "Back to group layout" asks for. */
  backConfirmOpen?: boolean
  /** Panels a section has not loaded yet, by section title. */
  more?: Record<string, number>
  /** The checkpoints the experiment has (product:PROP-005 B-58). */
  checkpoints?: Checkpoint[]
  /** Shows the list of checkpoints open. */
  checkpointsOpen?: boolean
  /**
   * A re-run: the first experiment and the checkpoint step. Line charts mark the range
   * copied from it.
   */
  rerunOf?: { name: string; step: number }
}

const props = withDefaults(defineProps<Props>(), {
  folded: () => [],
  query: '',
  hiddenOpen: false,
  chart: () => DEFAULT_CHART_SETTINGS,
  groupName: undefined,
  ownLayout: undefined,
  automaticOrder: false,
  notices: () => [],
  layoutMenuOpen: false,
  resetConfirmOpen: false,
  backConfirmOpen: false,
  more: () => ({}),
  checkpoints: () => [],
  checkpointsOpen: false,
  rerunOf: undefined,
})

// The button toggles its list, as in the app; a story can show it open from the start.
const checkpointsShown = ref(props.checkpointsOpen)
// A checkpoint whose file is gone can't be continued from, so it gets no mark on the charts.
const checkpointSteps = computed(() =>
  props.checkpoints.filter((checkpoint) => !checkpoint.missing).map((checkpoint) => checkpoint.step),
)

const PAGE = 50

const X_AXIS_LABELS: Record<XAxis, string> = { step: 'Step', time: 'Time from start' }

const metricNames = computed(() => props.panels.filter((panel) => panel.kind === 'chart').map((panel) => panel.name))

const sections = computed(() => panelSections(props.panels, props.query))
const hiddenFound = computed(() => hiddenMatches(props.panels, props.query))
const hidden = computed(() => props.panels.filter((panel) => panel.hidden))
// "Reset layout" appears only once the person changed something (product:PROP-005 B-30).
// A log scale and metrics added to a chart are part of the layout too (B-34, B-35).
const arranged = computed(() =>
  props.panels.some(
    (panel) =>
      panel.pinned || panel.hidden || panel.wide || (panel.kind === 'chart' && (panel.logScale || panel.added?.length)),
  ),
)

// The button toggles its menu, as in the app; a story can show it open from the start.
const layoutMenuShown = ref(props.layoutMenuOpen)
const layoutLabel = computed(() => {
  if (props.automaticOrder) return 'Layout · automatic'
  if (props.ownLayout) return 'Layout · this experiment'
  return props.groupName ? `Layout · ${props.groupName}` : 'Layout'
})
// An experiment switches between its group's layout and its own; a comparison only resets.
const layoutItems = computed(() => {
  const items: { label: string }[] = []
  // The temporary view only goes back: nothing is saved while it is on.
  if (props.automaticOrder) return [{ label: 'Show saved layout' }]
  if (props.ownLayout === false) items.push({ label: 'Use own layout' })
  if (props.ownLayout) items.push({ label: 'Back to group layout' })
  if (arranged.value) items.push({ label: 'Show automatic order' }, { label: 'Reset layout' })
  return items
})
const resetScope = computed(() => {
  if (props.ownLayout) return ' for this experiment'
  return props.groupName ? ` for every experiment in ${props.groupName}` : ''
})

function isFolded(title: string): boolean {
  return props.folded.includes(title)
}
</script>

<style scoped>
.panels {
  display: flex;
  flex-direction: column;
  gap: 24px;
}
.toolbar {
  display: flex;
  justify-content: space-between;
  align-items: center;
  gap: 12px;
}
.chart-settings {
  display: flex;
  align-items: center;
  gap: 8px;
  margin-right: auto;
  padding-left: 12px;
  font-size: 14px;
}
.setting-label {
  color: var(--p-text-muted-color);
}
.setting-label:not(:first-child) {
  margin-left: 12px;
}
.smoothing-track {
  width: 120px;
  margin: 0 6px;
}
.setting-value {
  min-width: 28px;
  font-variant-numeric: tabular-nums;
}
.toolbar-actions {
  display: flex;
  align-items: center;
  gap: 4px;
}
.layout-menu {
  position: absolute;
  top: calc(100% + 4px);
  right: 0;
  z-index: 2;
  white-space: nowrap;
}
.layout-menu-item {
  display: block;
  padding: 6px 12px;
  cursor: pointer;
}
.hidden-anchor {
  position: relative;
}
.hidden-list {
  position: absolute;
  top: calc(100% + 4px);
  right: 0;
  z-index: 2;
  min-width: 280px;
  padding: 8px 8px 8px 16px;
  border: 1px solid var(--p-content-border-color);
  border-radius: 8px;
  background-color: var(--p-card-background);
  box-shadow: var(--card-shadow);
  list-style: none;
}
.checkpoint-list {
  min-width: 320px;
  padding: 12px 16px;
  display: flex;
  flex-direction: column;
  gap: 10px;
  font-size: 14px;
}
.checkpoint-row {
  display: grid;
  grid-template-columns: auto 1fr;
  column-gap: 12px;
  row-gap: 2px;
}
.checkpoint-step {
  font-weight: 500;
}
.checkpoint-meta,
.checkpoint-note {
  color: var(--p-text-muted-color);
}
.checkpoint-path,
.checkpoint-rerun {
  grid-column: 1 / -1;
  font-size: 12px;
}
.checkpoint-path {
  font-family: monospace;
  color: var(--p-text-muted-color);
}
.checkpoint-link {
  color: var(--p-primary-color);
}
.checkpoint-note {
  font-size: 12px;
}
.hidden-row {
  display: flex;
  align-items: center;
  justify-content: space-between;
  gap: 16px;
  font-size: 14px;
}
.section {
  display: flex;
  flex-direction: column;
  gap: 12px;
}
.section-header {
  display: flex;
  align-items: center;
  gap: 8px;
  align-self: flex-start;
  padding: 0;
  border: none;
  background: none;
  color: inherit;
  font: inherit;
  cursor: pointer;
}
.section-header--static {
  cursor: default;
}
.section-title {
  font-size: 16px;
  font-weight: 500;
}
/* Sections Flow adds itself (Pinned, No prefix, Hidden), unlike a logged prefix. */
.section-title--own {
  font-weight: 400;
  color: var(--p-text-muted-color);
}
.hidden-found {
  max-width: 480px;
  padding-left: 24px;
  list-style: none;
}
.section-count {
  font-size: 14px;
  color: var(--p-text-muted-color);
}
.grid {
  display: grid;
  grid-template-columns: repeat(2, minmax(0, 1fr));
  gap: 20px;
}
.show-more {
  align-self: center;
}
.empty-message {
  font-size: 14px;
  color: var(--p-text-muted-color);
  text-align: center;
  padding: 20px;
}
</style>
