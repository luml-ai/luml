<template>
  <DynamicMetricsLoader v-if="metrics.loading || initializing" />
  <template
    v-else-if="bucketStore && (metrics.metricsNames.length || singleCatalog?.checkpoints?.length)"
  >
    <h2 v-if="showTitle" class="title">Dynamic Metrics</h2>
    <div class="panels">
      <div class="toolbar">
        <IconField v-if="metrics.metricsNames.length">
          <InputIcon><Search :size="12" /></InputIcon>
          <InputText
            v-model="query"
            placeholder="Search panels"
            size="small"
            data-testid="metric-filter"
          />
        </IconField>
        <LineChartSettings v-if="metrics.entries.length" :view="view" @change="saveSettings" />
        <div class="toolbar-actions">
          <Button
            v-if="canShare"
            label="Copy link to this view"
            severity="secondary"
            variant="text"
            size="small"
            @click="copyLink"
          />
          <template v-if="singleCatalog?.checkpoints?.length">
            <Button
              :label="`Checkpoints · ${singleCatalog.checkpoints.length}`"
              severity="secondary"
              variant="text"
              size="small"
              @click="checkpointList?.toggle($event)"
            >
              <template #icon><Flag :size="14" /></template>
            </Button>
            <Popover ref="checkpointList">
              <ul class="checkpoint-list">
                <li
                  v-for="checkpoint in singleCatalog.checkpoints"
                  :key="checkpoint.step"
                  class="checkpoint-row"
                >
                  <strong>Step {{ checkpoint.step.toLocaleString('en-US') }}</strong>
                  <span v-if="checkpoint.exists === false">File not found</span>
                  <span v-else>
                    {{
                      checkpoint.size == null
                        ? '–'
                        : formatBytes(checkpoint.size).replace('.0 ', ' ')
                    }}
                    <template v-if="checkpoint.logged_ms != null">
                      · saved {{ clock.format(checkpoint.logged_ms) }}
                    </template>
                  </span>
                  <code>{{ checkpoint.path }}</code>
                  <template v-if="experimentUrl">
                    <small v-for="run in checkpoint.reruns" :key="run.id">
                      Re-run: <a :href="experimentUrl(run.id, run.group_id)">{{ run.name }}</a>
                    </small>
                    <Button
                      v-if="checkpoint.exists !== false"
                      label="Re-run from this checkpoint"
                      variant="link"
                      size="small"
                      @click="
                        () => {
                          checkpointList?.hide()
                          emit('rerun', checkpoint)
                        }
                      "
                    />
                  </template>
                </li>
                <li>Flow keeps where each file is, not a copy of it.</li>
              </ul>
            </Popover>
          </template>
          <template v-if="hidden.length">
            <Button
              :label="`Hidden · ${hidden.length}`"
              severity="secondary"
              variant="text"
              size="small"
              @click="hiddenList?.toggle($event)"
            >
              <template #icon><EyeOff :size="14" /></template>
            </Button>
            <Popover ref="hiddenList">
              <ul class="hidden-list">
                <li v-for="name in hidden" :key="name" class="hidden-row">
                  <span>{{ name }}</span>
                  <Button
                    v-if="editable"
                    label="Show"
                    severity="secondary"
                    variant="text"
                    size="small"
                    :disabled="saving"
                    @click="toggle('hidden', name)"
                  />
                </li>
              </ul>
            </Popover>
          </template>
          <template v-if="layoutItems.length">
            <Button
              v-tooltip.top="layoutHint"
              :label="layoutLabel"
              :aria-label="layoutHint ? `${layoutLabel}. ${layoutHint}` : undefined"
              severity="secondary"
              variant="text"
              size="small"
              :disabled="saving"
              @click="layoutMenu?.toggle($event)"
            />
            <Menu ref="layoutMenu" :model="layoutItems" popup>
              <template v-if="layoutHint" #start>
                <p class="layout-hint">{{ layoutHint }}</p>
              </template>
            </Menu>
          </template>
        </div>
      </div>

      <section v-for="section in sections" :key="section.id" class="section">
        <button
          type="button"
          class="section-header"
          :aria-expanded="!section.folded"
          @click="saveSettings({ folded: toggled(view.folded, section.id) })"
        >
          <component :is="section.folded ? ChevronRight : ChevronDown" :size="16" />
          <Pin v-if="section.id === 'pinned'" :size="14" />
          <span
            class="section-title"
            :class="{ 'section-title--own': !section.id.startsWith('prefix:') }"
          >
            {{ section.title }}
          </span>
          <span class="section-count">{{ section.total }}</span>
        </button>
        <template v-if="!section.folded">
          <div class="panel-grid">
            <template v-for="metric in section.entries" :key="metric.key">
              <MediaPanel
                v-if="metric.media"
                :class="{ wide: wide.has(metric.key) }"
                :name="metric.key"
                :runs="metric.media"
                :models-info="modelsInfo"
                :settings="view.media?.[metric.key]"
                :steps="linkedSteps"
                :linkable="linkable"
                v-model:step="step"
                @steps="(steps, linked) => updateSteps(metric.key, steps, linked)"
                @settings="saveSettings({ media: { ...view.media, [metric.key]: $event } })"
              >
                <Button
                  v-if="editable"
                  aria-label="Panel menu"
                  severity="secondary"
                  variant="text"
                  :disabled="saving"
                  @click="openPanelMenu($event, metric.key)"
                >
                  <template #icon><EllipsisVertical :size="14" /></template>
                </Button>
              </MediaPanel>
              <DistributionPanel
                v-if="metric.distributions"
                :class="{ wide: wide.has(metric.key) }"
                :name="metric.key"
                :rerun="singleCatalog?.rerun"
                :model-ids="metric.distributions"
                :models-info="modelsInfo"
              >
                <template #actions="{ exportChart }">
                  <Button
                    aria-label="Panel menu"
                    severity="secondary"
                    variant="text"
                    :disabled="saving"
                    @click="openPanelMenu($event, metric.key, exportChart, true)"
                  >
                    <template #icon><EllipsisVertical :size="14" /></template>
                  </Button>
                </template>
              </DistributionPanel>
              <DynamicMetricsItem
                v-if="metric.range"
                :class="{ wide: wide.has(metric.key) }"
                :catalog="singleCatalog"
                :store="bucketStore"
                :metric-name="metric.key"
                :model-ids="metrics.modelIds"
                :full-range="metric.range"
                :models-info="modelsInfo"
                :added="metric.added"
                :log-scale="metric.logScale"
                :smoothing="view.smoothing"
                :by-time="view.xAxis === 'time'"
                @remove="toggleMetric(metric.key, $event)"
              >
                <template #actions="{ exportChart }">
                  <Button
                    aria-label="Panel menu"
                    severity="secondary"
                    variant="text"
                    :disabled="saving"
                    @click="openPanelMenu($event, metric.key, exportChart)"
                  >
                    <template #icon><EllipsisVertical :size="14" /></template>
                  </Button>
                </template>
              </DynamicMetricsItem>
            </template>
          </div>
          <Button
            v-if="section.left"
            class="show-more"
            size="small"
            severity="secondary"
            variant="outlined"
            :label="`Show ${Math.min(METRICS_LIMIT, section.left)} more · ${section.left} left`"
            @click="limits.set(section.id, section.entries.length + METRICS_LIMIT)"
          />
        </template>
      </section>
      <section v-if="hiddenFound.length" class="section">
        <div class="section-header">
          <EyeOff :size="14" />
          <span class="section-title section-title--own">Hidden</span>
          <span class="section-count">{{ hiddenFound.length }}</span>
        </div>
        <ul class="hidden-found">
          <li v-for="name in hiddenFound" :key="name" class="hidden-row">
            <span>{{ name }}</span>
            <Button
              v-if="editable"
              label="Show"
              severity="secondary"
              variant="text"
              size="small"
              :disabled="saving"
              @click="toggle('hidden', name)"
            />
          </li>
        </ul>
      </section>
      <p
        v-if="metrics.metricsNames.length && !sections.length && !hiddenFound.length"
        class="empty-message"
      >
        No panels match the search.
      </p>
      <Menu ref="panelMenu" :model="panelItems" popup>
        <template #item="{ item, props: menu }">
          <a v-bind="menu.action" class="menu-item">
            {{ item.label }}
            <Check v-if="item.checked" :size="14" />
          </a>
        </template>
      </Menu>
      <Popover ref="picker">
        <div class="picker">
          <InputText
            v-model="metricSearch"
            placeholder="Search metrics"
            size="small"
            fluid
            autofocus
          />
          <label v-for="name in candidates" :key="name" class="picker-row">
            <Checkbox
              binary
              :disabled="saving"
              :model-value="selectedMetrics.includes(name)"
              @update:model-value="toggleMetric(selected, name)"
            />
            {{ name }}
          </label>
        </div>
      </Popover>
      <Dialog
        v-if="confirmation"
        visible
        modal
        :header="confirmation.header"
        style="max-width: min(440px, 95vw)"
        @update:visible="confirmation = null"
      >
        {{ confirmation.message }}
        <template #footer>
          <Button
            label="Cancel"
            severity="secondary"
            variant="outlined"
            @click="confirmation = null"
          />
          <Button :label="confirmation.label" @click="confirmation.accept()" />
        </template>
      </Dialog>
    </div>
  </template>
</template>

<script lang="ts">
// Survives switching tabs within the app, but never a page reload.
const automaticViews = new Set<string>()
</script>

<script setup lang="ts">
import { computed, onBeforeUnmount, reactive, ref, shallowRef, watch } from 'vue'
import { useEventListener } from '@vueuse/core'
import {
  Button,
  Checkbox,
  Dialog,
  IconField,
  InputIcon,
  InputText,
  Menu,
  Popover,
  useToast,
} from 'primevue'
import type { MenuItem } from 'primevue/menuitem'
import type { ExportFormat } from './dynamic-metrics.interface'
import {
  Check,
  ChevronDown,
  ChevronRight,
  EllipsisVertical,
  EyeOff,
  Flag,
  Pin,
  Search,
} from '@lucide/vue'
import type { ModelsInfo } from '@/interfaces/interfaces'
import { useDynamicMetricsStore } from '@/store/dynamic-metrics'
import { useMediaSteps } from '@/hooks/useMediaSteps'
import { useEvalsStore } from '@/store/evals'
import { METRICS_LIMIT } from '@/store/dynamic-metrics/dynamic-metrics.data'
import { plotlyService } from '@/services/PlotlyService'
import { simpleErrorToast, simpleSuccessToast } from '@/lib/primevue/data/toasts'
import {
  automatic,
  parseLayout,
  snapshotLayout,
  type PanelLayout,
  type PanelSource,
  type LayoutCopy,
} from '@/panels/layout'
import { openView, saveView, type PanelView } from '@/panels/storage'
import { makeLayoutLink, readLayoutLink } from '@/panels/link'
import { formatBytes } from '../ui/largeValue'
import type { Checkpoint, MediaKind } from '@/metric-buckets/types'
import DistributionPanel from './DistributionPanel.vue'
import MediaPanel from './MediaPanel.vue'
import LineChartSettings from './LineChartSettings.vue'
import DynamicMetricsItem from './DynamicMetricsItem.vue'
import DynamicMetricsLoader from './DynamicMetricsLoader.vue'

const props = withDefaults(
  defineProps<{
    modelsInfo: ModelsInfo
    showTitle?: boolean
    experimentUrl?: (id: string, groupId: string) => string
    /** Without a source, show the read-only copy from the archive. */
    panelSource?: PanelSource
  }>(),
  { showTitle: true },
)

const emit = defineEmits<{ rerun: [checkpoint: Checkpoint] }>()
const metrics = useDynamicMetricsStore()
const singleCatalog = computed(() => {
  const ids = Object.keys(props.modelsInfo)
  return ids.length === 1 ? metrics.catalogs?.catalogs.get(ids[0]!) : undefined
})
const clock = new Intl.DateTimeFormat('en-GB', { hour: '2-digit', minute: '2-digit' })
const checkpointList = ref<InstanceType<typeof Popover>>()
const evalsStore = useEvalsStore()
const bucketStore = computed(() => evalsStore.metricBucketStore)
const toast = useToast()
const initializing = ref(false)
const saving = ref(false)
const tracker = shallowRef<LayoutCopy>()
const own = computed(() => !!tracker.value?.layout)
const groupName = ref('')
const scope = ref('')
const key = computed(() => (scope.value ? 'luml.experiments.view.' + scope.value : ''))
const name = ref('')
const base = shallowRef(automatic)
const view = ref<PanelView>({ folded: [], layout: null })
const temporary = ref(false)
const linked = shallowRef<PanelLayout | null>(null)
const canShare = computed(
  () => props.panelSource?.kind === 'artifact' || props.panelSource?.kind === 'collection',
)
const editable = computed(
  () =>
    !temporary.value && (!!tracker.value || canShare.value || props.panelSource?.kind === 'groups'),
)
const saved = computed(() => {
  if (!props.panelSource && view.value.archive) return { ...base.value, ...view.value.archive }
  return linked.value ?? view.value.layout ?? base.value
})
const layout = computed(() => (temporary.value ? automatic : saved.value))
const { step, linkedSteps, linkable, updateSteps } = useMediaSteps()
const query = ref('')
const limits = reactive(new Map<string, number>())
const hiddenList = ref<InstanceType<typeof Popover>>()
const layoutMenu = ref<InstanceType<typeof Menu>>()
const panelMenu = ref<InstanceType<typeof Menu>>()
const selected = ref('')
const confirmation = ref<{
  label: string
  header: string
  message: string
  accept: () => void
} | null>(null)

plotlyService.preload()
watch(bucketStore, (store) => metrics.load(store), { immediate: true })
onBeforeUnmount(() => metrics.reset())

type TrackerSource = Extract<PanelSource, { kind: 'tracker' }>

function showTracker(source: TrackerSource, copy: LayoutCopy) {
  const id = copy.layout && source.experimentId
  const previous = key.value
  tracker.value = copy
  groupName.value = copy.group_name
  name.value = (id && props.modelsInfo[id]?.name) || copy.group_name
  scope.value = id ? `experiment.${id}` : copy.group_id
  base.value = copy.layout ?? copy.group_layout ?? automatic
  if (previous && previous !== key.value) {
    view.value = { ...openView(key.value), layout: null }
    temporary.value = automaticViews.has(key.value)
  }
}

let saves = 0
async function loadTracker(source: TrackerSource): Promise<void> {
  const started = saves
  const copy = await source.load()
  if (source !== props.panelSource) return
  // A layout read before a save would bring back the old one, and with it the old owner.
  if (started !== saves) return loadTracker(source)
  showTracker(source, {
    ...copy,
    layout: source.experimentId ? parseLayout(copy.layout) : null,
    group_layout: parseLayout(copy.group_layout),
  })
}

metrics.$onAction(({ name, after }) => {
  const source = props.panelSource
  if (name === 'refresh' && source?.kind === 'tracker') {
    after(() =>
      loadTracker(source).catch(() => toast.add(simpleErrorToast('Failed to load layout'))),
    )
  }
})

// Opening a link to this same page can change just its fragment.
const fragmentChanges = ref(0)
useEventListener('hashchange', () => {
  if (canShare.value) fragmentChanges.value++
})

watch(
  [() => !!metrics.catalogs, () => props.panelSource, fragmentChanges],
  async ([ready, source], _, onCleanup) => {
    if (!ready || !metrics.catalogs) {
      initializing.value = false
      return
    }
    let cancelled = false
    onCleanup(() => {
      cancelled = true
    })
    initializing.value = true
    step.value = undefined
    temporary.value = false
    tracker.value = undefined
    linked.value = null
    groupName.value = scope.value = name.value = ''
    base.value = automatic
    confirmation.value = null
    limits.clear()
    const copies = Object.keys(props.modelsInfo).map(
      (id) => metrics.catalogs?.catalogs.get(id)?.layoutCopy,
    )
    try {
      if (source?.kind === 'tracker') {
        await loadTracker(source)
      } else if (source?.kind === 'groups') {
        scope.value = 'groups'
        name.value = 'Groups comparison'
      } else if (source) {
        const start = snapshotLayout(source, copies)
        base.value = start.layout
        scope.value = `${start.kind}.${start.id}`
        name.value = start.name
        if (start.kind === 'group') groupName.value = start.name
        if (location.hash.startsWith('#layout=')) {
          const shared = await readLayoutLink(location.hash, metrics.metricsNames)
          if (cancelled) return
          linked.value = shared
          if (!shared)
            toast.add({
              severity: 'warn',
              summary: 'Layout not applied',
              detail: 'This link was made for a different set of panels.',
              life: 5000,
            })
        }
      } else {
        const id = metrics.modelIds[0] ?? ''
        scope.value = copies[0]?.group_id || id
        name.value = copies[0]?.group_name || props.modelsInfo[id]?.name || id
        base.value = copies[0]?.layout ?? automatic
      }
      if (cancelled) return
      view.value = openView(key.value)
      if (!source || tracker.value) view.value.layout = null
      temporary.value = !linked.value && automaticViews.has(key.value)
    } catch {
      if (!cancelled) {
        view.value = { folded: [], layout: null }
        toast.add(simpleErrorToast('Failed to load layout'))
      }
    } finally {
      if (!cancelled) initializing.value = false
    }
  },
  { immediate: true },
)

function persist() {
  if (!key.value) return
  if (linked.value && !temporary.value) {
    linked.value = null
    automaticViews.delete(key.value)
    history.replaceState(history.state, '', location.pathname + location.search)
  }
  for (const notice of saveView(key.value, name.value, view.value))
    toast.add({ ...notice, life: 5000 })
}

function saveSettings(settings: Partial<PanelView>) {
  Object.assign(view.value, settings)
  if (linked.value && !temporary.value) view.value.layout = linked.value
  persist()
}

async function change(next: PanelLayout | null, personal = own.value) {
  confirmation.value = null
  if (temporary.value || saving.value) return
  if (!props.panelSource && next) {
    view.value.archive = { log_scale: next.log_scale, added: next.added }
    persist()
    return
  }
  if (!editable.value) return
  const source = props.panelSource
  const copy = tracker.value
  if (source?.kind !== 'tracker' || !copy) {
    view.value.layout = next
    persist()
    return
  }
  saving.value = true
  try {
    await source.save(copy.group_id, personal, next)
    saves++
    if (source !== props.panelSource) return
    const settings = view.value
    showTracker(source, personal ? { ...copy, layout: next } : { ...copy, group_layout: next })
    if (personal && next && !copy.layout) {
      view.value = settings
      temporary.value = false
      automaticViews.delete(key.value)
      persist()
    }
    if (personal && !next)
      await loadTracker(source).catch(() => toast.add(simpleErrorToast('Failed to load layout')))
  } catch {
    toast.add(simpleErrorToast('Failed to save layout'))
  } finally {
    saving.value = false
  }
}

function toggled(list: string[], item: string) {
  return list.includes(item) ? list.filter((value) => value !== item) : [...list, item]
}

function toggle(field: 'hidden' | 'wide' | 'pinned' | 'log_scale', panel: string) {
  change({ ...layout.value, [field]: toggled(layout.value[field], panel) })
}

const picker = ref<InstanceType<typeof Popover>>()
const metricSearch = ref('')
const candidates = computed(() => {
  const filter = metricSearch.value.trim().toLowerCase()
  return metrics.entries
    .map(({ key }) => key)
    .filter((key) => key !== selected.value && key.toLowerCase().includes(filter))
})

function additions(panel: string) {
  const { added } = layout.value
  return Array.isArray(added[panel]) ? added[panel] : []
}

const selectedMetrics = computed(() => additions(selected.value))
function toggleMetric(panel: string, key: string) {
  const names = toggled(additions(panel), key)
  const added = { ...layout.value.added, [panel]: names }
  if (!names.length) delete added[panel]
  change({ ...layout.value, added })
}

let anchor: HTMLElement
const download = shallowRef<(format: ExportFormat) => Promise<void>>()
const distributionMenu = ref(false)
function openPanelMenu(
  event: Event,
  panel: string,
  exportChart?: typeof download.value,
  distribution = false,
) {
  distributionMenu.value = distribution
  anchor = event.currentTarget as HTMLElement
  download.value = exportChart
  selected.value = panel
  panelMenu.value?.toggle(event)
}

const panelItems = computed(() => {
  const items: MenuItem[] = []
  if (editable.value)
    items.push(
      {
        label: layout.value.pinned.includes(selected.value) ? 'Unpin' : 'Pin to top',
        command: () => toggle('pinned', selected.value),
      },
      {
        label: wide.value.has(selected.value) ? 'Normal width' : 'Full width',
        command: () => toggle('wide', selected.value),
      },
      { label: 'Hide', command: () => toggle('hidden', selected.value) },
    )
  if (!download.value) return items
  if (items.length) items.push({ separator: true })
  if (!temporary.value && !distributionMenu.value)
    items.push(
      {
        label: 'Log scale',
        checked: layout.value.log_scale.includes(selected.value),
        command: () => toggle('log_scale', selected.value),
      },
      {
        label: 'Add metric…',
        command: ({ originalEvent }) => {
          metricSearch.value = ''
          picker.value?.show(originalEvent, anchor)
        },
      },
      { separator: true },
    )
  for (const format of ['png', 'svg', 'csv'] as const) {
    items.push({
      label: 'Export ' + format.toUpperCase(),
      command: async () => {
        try {
          await download.value?.(format)
        } catch {
          toast.add(simpleErrorToast('Failed to export chart'))
        }
      },
    })
  }
  return items
})

function showAutomatic(enabled: boolean) {
  temporary.value = enabled
  if (enabled) automaticViews.add(key.value)
  else automaticViews.delete(key.value)
}

const layoutLabel = computed(() => {
  if (temporary.value) return 'Layout · automatic'
  if (own.value) return 'Layout · this experiment'
  return groupName.value ? `Layout · ${groupName.value}` : 'Layout'
})
const changed = computed(() => !!(view.value.layout || linked.value))
const layoutHint = computed(() => {
  if (temporary.value || !editable.value) return undefined
  if (!tracker.value) {
    if (changed.value) return 'Your layout changes are kept in this browser only.'
    return canShare.value
      ? 'This is the uploaded layout. Changes you make are kept in this browser only.'
      : 'Changes you make are kept in this browser only.'
  }
  if (own.value) return 'Changes apply only to this experiment.'
  return groupName.value ? `Changes apply to every experiment in ${groupName.value}.` : undefined
})
const layoutItems = computed(() => {
  if (temporary.value) return [{ label: 'Show saved layout', command: () => showAutomatic(false) }]
  const items = []
  if (tracker.value && props.panelSource?.kind === 'tracker' && props.panelSource.experimentId) {
    if (!own.value)
      items.push({ label: 'Use own layout', command: () => change(layout.value, true) })
    else
      items.push({
        label: 'Back to group layout',
        command: () => {
          confirmation.value = {
            label: 'Back to group layout',
            accept: () => change(null, true),
            header: 'Go back to the group layout?',
            message: `This experiment's own layout is removed. It shows the layout of ${groupName.value} again, and changes apply to every experiment in the group.`,
          }
        },
      })
  }
  const { pinned, hidden, wide, log_scale, added } = saved.value
  const arranged =
    pinned.length || hidden.length || wide.length || log_scale.length || Object.keys(added).length
  // Where the layout can be changed both actions are always listed, so that they can be found.
  if (arranged || editable.value)
    items.push({
      label: 'Show automatic order',
      disabled: !arranged,
      command: () => showAutomatic(true),
    })
  const canReset = tracker.value ? arranged : changed.value
  if (editable.value) {
    items.push({
      label: 'Reset layout',
      disabled: !canReset,
      command: () => {
        const personal = own.value
        const scope = personal
          ? ' for this experiment'
          : tracker.value
            ? ` for every experiment in ${groupName.value}`
            : ''
        confirmation.value = {
          label: 'Reset layout',
          accept: () => change(personal ? automatic : null, personal),
          header: 'Reset the layout?',
          message: canShare.value
            ? 'Your layout changes are removed. The uploaded layout is shown again.'
            : `Pinned, hidden and full-width panels, log scales and metrics added to charts go back to the automatic layout${scope}.`,
        }
      },
    })
  }
  return items
})

async function copyLink() {
  try {
    const link = await makeLayoutLink(location.href, metrics.metricsNames, layout.value)
    if (!link) {
      toast.add({
        severity: 'warn',
        summary: 'Link not copied',
        detail: 'This view is too large for a link.',
        life: 5000,
      })
      return
    }
    await navigator.clipboard.writeText(link)
    toast.add(simpleSuccessToast('Link copied'))
  } catch {
    toast.add(simpleErrorToast('Link not copied'))
  }
}

const search = computed(() => query.value.trim().toLowerCase())
watch(search, () => limits.clear())
const wide = computed(() => new Set(layout.value.wide))
const hiddenKeys = computed(() => new Set(layout.value.hidden))
const hidden = computed(() => metrics.metricsNames.filter((key) => hiddenKeys.value.has(key)))
const hiddenFound = computed(() =>
  search.value ? hidden.value.filter((key) => key.toLowerCase().includes(search.value)) : [],
)

const noAdditions: string[] = []
const mediaPanels = computed(() => {
  const media = new Map<string, Map<string, MediaKind>>()
  for (const [id, catalog] of metrics.catalogs?.catalogs ?? []) {
    for (const { key, kind } of catalog.media ?? []) {
      if (!media.has(key)) media.set(key, new Map())
      media.get(key)!.set(id, kind)
    }
  }
  return media
})
const distributionPanels = computed(() => {
  const panels = new Map<string, string[]>()
  for (const [id, catalog] of metrics.catalogs?.catalogs ?? []) {
    for (const { key } of catalog.distributions ?? []) {
      if (!panels.has(key)) panels.set(key, [])
      panels.get(key)!.push(id)
    }
  }
  return panels
})
const charts = computed(() => {
  const ranges = new Map(metrics.entries.map(({ key, range }) => [key, range]))
  const logs = new Set(layout.value.log_scale)
  return metrics.metricsNames.map((key) => {
    const range = ranges.get(key)
    const media = mediaPanels.value.get(key)
    const distributions = distributionPanels.value.get(key)
    const names = additions(key)
    const logScale = logs.has(key)
    if (!range || !names.length)
      return { key, media, distributions, added: noAdditions, logScale, range }
    const added = [...new Set(names)].filter((name) => name !== key && ranges.has(name))
    let { first, last } = range
    for (const name of added) {
      const other = ranges.get(name)!
      first = Math.min(first, other.first)
      last = Math.max(last, other.last)
    }
    return { key, media, distributions, added, logScale, range: { first, last } }
  })
})

const sections = computed(() => {
  type Section = { title: string; entries: typeof charts.value }
  const groups = new Map<string, Section>()
  const pinned = new Map(layout.value.pinned.map((key, index) => [key, index]))
  groups.set('pinned', { title: 'Pinned', entries: [] })
  for (const metric of charts.value) {
    const { key } = metric
    const slash = key.indexOf('/')
    const title = slash > 0 ? key.slice(0, slash) : 'No prefix'
    const id = slash > 0 ? 'prefix:' + title : 'none'
    if (!groups.has(id)) groups.set(id, { title, entries: [] })
    if (hiddenKeys.value.has(key) || !key.toLowerCase().includes(search.value)) continue
    groups.get(pinned.has(key) ? 'pinned' : id)!.entries.push(metric)
  }
  groups.get('pinned')!.entries.sort((a, b) => pinned.get(a.key)! - pinned.get(b.key)!)
  const folded = new Set(view.value.folded)
  return [...groups].flatMap(([id, { title, entries }]) => {
    if (!entries.length) return []
    const limit = limits.get(id) ?? METRICS_LIMIT
    return [
      {
        id,
        title,
        folded: folded.has(id),
        total: entries.length,
        entries: entries.slice(0, limit),
        left: Math.max(0, entries.length - limit),
      },
    ]
  })
})
</script>

<style scoped>
.panels,
.section {
  display: flex;
  flex-direction: column;
  gap: 24px;
}
.title {
  font-size: 20px;
  font-weight: 500;
}
.toolbar,
.toolbar-actions,
.section-header,
.hidden-row {
  display: flex;
  align-items: center;
}
.toolbar,
.toolbar-actions {
  flex-wrap: wrap;
}
.toolbar {
  justify-content: space-between;
  gap: 12px;
}
.picker-row,
.menu-item {
  display: flex;
  align-items: center;
  gap: 8px;
  font-size: 14px;
}
.menu-item {
  justify-content: space-between;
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
.toolbar-actions {
  gap: 4px;
}
.section {
  gap: 12px;
}
.section-header {
  gap: 8px;
  align-self: flex-start;
  padding: 0;
  border: none;
  background: none;
  color: inherit;
  font: inherit;
}
button.section-header {
  cursor: pointer;
}
.section-title {
  font-size: 16px;
  font-weight: 500;
  overflow-wrap: anywhere;
}
.section-title--own,
.section-count,
.empty-message {
  color: var(--p-text-muted-color);
  font-weight: 400;
}
.section-count,
.empty-message,
.hidden-row {
  font-size: 14px;
}
.panel-grid {
  display: grid;
  grid-template-columns: repeat(2, minmax(0, 1fr));
  gap: 20px;
}
.wide {
  grid-column: 1 / -1;
}
.show-more {
  align-self: center;
}
.hidden-list,
.hidden-found {
  list-style: none;
  max-height: 50vh;
  overflow: auto;
}
.hidden-list {
  min-width: 250px;
  max-width: min(420px, 80vw);
  padding: 0;
}
.hidden-found {
  max-width: 480px;
  padding-left: 24px;
}
.hidden-row {
  justify-content: space-between;
  gap: 16px;
  overflow-wrap: anywhere;
}
.empty-message {
  text-align: center;
  padding: 20px;
}
.layout-hint {
  max-width: 260px;
  margin: 0;
  padding: 8px 12px;
  color: var(--p-text-muted-color);
  font-size: 12px;
  overflow-wrap: anywhere;
}
.checkpoint-list {
  display: flex;
  flex-direction: column;
  gap: 10px;
  width: min(320px, 75vw);
  max-height: 60vh;
  overflow: auto;
  padding: 0;
  margin: 0;
  list-style: none;
  color: var(--p-text-muted-color);
  font-size: 12px;
}
.checkpoint-row {
  display: grid;
  grid-template-columns: auto 1fr;
  gap: 2px 12px;
  overflow-wrap: anywhere;
  font-size: 14px;
}
.checkpoint-row strong {
  font-weight: 500;
  color: var(--p-text-color);
}
.checkpoint-row code,
.checkpoint-row small,
.checkpoint-row button {
  grid-column: 1 / -1;
  font-size: 12px;
}
.checkpoint-row a {
  color: var(--p-primary-color);
}
.checkpoint-row button {
  justify-self: start;
  padding: 2px 0;
}
</style>
