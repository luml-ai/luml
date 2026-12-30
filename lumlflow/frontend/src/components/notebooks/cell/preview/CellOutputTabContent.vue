<template>
  <p v-if="shown.status === 'loading'" class="text-sm text-muted-color">Loading…</p>
  <p v-else-if="shown.status === 'error'" class="text-sm text-muted-color">
    {{ shown.message }}
  </p>
  <CellPreviewBlocks
    v-else-if="shown.status === 'ready'"
    :key="id"
    :experiment-id="id"
    :blocks="shown.blocks"
    :tracker="shown.tracker"
    :catalog="catalog"
    :unavailable="unavailable"
    :truncated="shown.truncated"
    :compact="compact"
    :fill="fill"
    :slug="slug"
    :output="output"
  />
</template>

<script setup lang="ts">
import { computed, shallowRef, watch } from 'vue'
import { isAxiosError } from 'axios'
import type { MetricCatalogWire } from '@luml/experiments'
import { apiService } from '@/api/api.service'
import type { TrackerPanelBlock } from '@/api/slices/workspace/workspace.interface'
import { useLivePanels } from '@/hooks/useLivePanels'
import { useFlowStore } from '@/store/flow'
import type { CellOutputTabContentProps } from './preview.interface'
import CellPreviewBlocks from './CellPreviewBlocks.vue'

const props = defineProps<CellOutputTabContentProps>()
const flow = useFlowStore()
const live = computed(() => {
  if (!props.slug || !props.output) return
  const cell = flow.cells.find((cell) => cell.slug === props.slug)
  if (cell?.kinds[props.output] !== 'experiment') return
  const run = flow.liveRuns.find((run) => run.slug === props.slug && run.experiment_id)
  if (!run?.experiment_id || !run.store) return
  return { id: run.experiment_id, store: run.store }
})
const stored = computed(() => {
  if (props.content.status !== 'ready') return
  return props.content.blocks.find(
    (block): block is TrackerPanelBlock =>
      block.block === 'media' || block.block === 'distribution',
  )
})
const liveId = computed(() => live.value?.id)
const id = computed(() => liveId.value ?? stored.value?.experiment_id)
// The tracker accepts these IDs as one path segment. A notebook can be imported.
const validId = computed(
  () => typeof id.value === 'string' && /^[A-Za-z0-9_-]{1,128}$/.test(id.value),
)
const catalog = shallowRef<MetricCatalogWire>()
const unavailable = shallowRef<string>()
const group = shallowRef<{ group_id: string | null; group: string }>()
const deleted = 'Not available: the experiment this was logged to was deleted.'
const failed = 'Data could not be loaded.'
const referenceError = computed(() => {
  if (!id.value) return
  if (!validId.value) return failed
  if (live.value || props.content.status !== 'ready') return
  const tracker = props.content.tracker
  if (tracker?.state === 'missing') return deleted
  if (
    tracker &&
    (tracker.state !== 'ok' || tracker.id !== id.value || tracker.store !== stored.value?.store)
  )
    return failed
  return undefined
})

async function readCatalog(signal: AbortSignal) {
  const experiment = id.value
  if (!experiment || !validId.value) return
  try {
    const next = await apiService.getExperimentMetricCatalog(experiment, signal)
    if (signal.aborted || unavailable.value === deleted) return
    catalog.value = next
    unavailable.value = undefined
  } catch (error) {
    if (signal.aborted || unavailable.value === deleted) return
    if (isAxiosError(error) && error.response?.status === 404) unavailable.value = deleted
    else if (!catalog.value) unavailable.value = failed
  }
}

watch(
  [
    id,
    liveId,
    referenceError,
    () => !liveId.value && flow.experimentRemovals[props.slug ?? ''],
    () => !liveId.value && flow.journalCatchUps,
  ],
  (_, __, cleanup) => {
    catalog.value = undefined
    unavailable.value = referenceError.value
    group.value = undefined
    if (!id.value || unavailable.value) return
    const controller = new AbortController()
    cleanup(() => controller.abort())
    if (live.value) {
      void apiService
        .getExperiment(id.value)
        .then((run) => {
          if (!controller.signal.aborted)
            group.value = {
              group_id: run.group_id,
              group: run.group_name ?? flow.currentFlow ?? '',
            }
        })
        .catch(() => undefined)
    }
    void readCatalog(controller.signal)
  },
  { immediate: true },
)
useLivePanels(
  () =>
    liveId.value && validId.value && unavailable.value !== deleted
      ? [{ id: liveId.value, status: 'active' }]
      : [],
  readCatalog,
  () => {
    unavailable.value = deleted
  },
)

const shown = computed(() => {
  const run = live.value
  if (!run) return props.content
  // Keep the existing copy visible until the first live panel arrives.
  if (
    !stored.value &&
    props.content.status === 'ready' &&
    !catalog.value?.media?.length &&
    !catalog.value?.distributions?.length
  )
    return props.content
  if (unavailable.value && !catalog.value)
    return { status: 'error' as const, message: unavailable.value }
  if (!catalog.value) return { status: 'loading' as const }
  const panels = [...(catalog.value.media ?? []), ...(catalog.value.distributions ?? [])]
  const blocks = panels
    .sort((a, b) => a.position - b.position)
    .map(
      (panel): TrackerPanelBlock => ({
        block: 'kind' in panel ? 'media' : 'distribution',
        experiment_id: run.id,
        store: run.store,
        key: panel.key,
      }),
    )
  return {
    status: 'ready' as const,
    blocks,
    truncated: false,
    tracker: group.value,
  }
})
</script>
