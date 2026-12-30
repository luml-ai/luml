<template>
  <DynamicMetricsItemContent
    :title="name"
    :inline="inline"
    :unavailable="unavailable"
    :loading="loading"
    :error="error"
    :aggregation-steps="null"
    :shown-every="every"
    :class="{ 'distribution-card': !inline }"
  >
    <template #actions><slot name="actions" :export-chart="exportChart" /></template>
    <DistributionPlot
      v-if="runs.length"
      ref="plot"
      :inline="inline"
      v-model:own="own"
      :runs="runs"
      :rerun="rerun"
      @stride="every = $event"
      @error="error = $event"
    />
    <template #scaled>
      <DistributionPlot
        v-if="runs.length"
        v-model:own="own"
        :runs="runs"
        :rerun="rerun"
        scaled
        @error="error = $event"
      />
    </template>
  </DynamicMetricsItemContent>
</template>

<script setup lang="ts">
import { computed, ref, shallowRef, watch } from 'vue'
import { useLocalStorage } from '@vueuse/core'
import { from } from 'arquero'
import type { ModelsInfo } from '@/interfaces/interfaces'
import type { Rerun } from '@/metric-buckets/types'
import type { DistributionRun } from '@/lib/metric-charts/distributions'
import { usePanelProvider } from '@/hooks/usePanelProvider'
import { downloadFileFromBlob, spreadsheetText } from '@/helpers/files'
import type { ExportFormat } from './dynamic-metrics.interface'
import DistributionPlot from './DistributionPlot.vue'
import DynamicMetricsItemContent from './DynamicMetricsItemContent.vue'

const props = defineProps<{
  name: string
  inline?: boolean
  unavailable?: string
  modelIds: string[]
  modelsInfo: ModelsInfo
  rerun?: Rerun
}>()
const provider = usePanelProvider()
const runs = shallowRef<DistributionRun[]>([])
const plot = ref<InstanceType<typeof DistributionPlot>>()
const loading = ref(false)
const error = ref<string | null>(null)
const every = ref(1)
// Which panels show each experiment of a comparison on its own value axis, by panel name.
const ownAxes = useLocalStorage<Record<string, boolean>>(
  'luml.experiments.distributions.ownAxes',
  {},
)
const own = computed({
  get: () => !!ownAxes.value[props.name],
  set: (value) => {
    ownAxes.value = { ...ownAxes.value, [props.name]: value }
  },
})

watch(
  () => props.modelIds,
  async (ids, _, cleanup) => {
    if (!ids.length) return
    const controller = new AbortController()
    cleanup(() => controller.abort())
    loading.value = true
    error.value = null
    try {
      const results = await provider().getDistributionPoints?.(props.name, ids, controller.signal)
      if (controller.signal.aborted) return
      if (!results) throw new Error()
      runs.value = results.flatMap((result) => {
        if (!result.ok) {
          error.value = result.error.message
          return []
        }
        const info = props.modelsInfo[result.modelId]!
        return result.value.length ? [{ ...info, points: result.value }] : []
      })
    } catch {
      if (!controller.signal.aborted) error.value = 'Data could not be loaded.'
    } finally {
      if (!controller.signal.aborted) loading.value = false
    }
  },
  { immediate: true },
)

async function exportChart(format: ExportFormat) {
  if (!plot.value || loading.value || error.value) throw new Error('Distribution unavailable')
  const filename = props.name.replace(/[^\p{L}\p{N}_.-]+/gu, '_') || 'distribution'
  if (format !== 'csv') return plot.value.exportImage(format, filename, props.name)

  const rows = runs.value.flatMap((run) =>
    run.points.map((point) => ({
      experiment: spreadsheetText(run.name),
      distribution: spreadsheetText(props.name),
      ...point,
      counts: JSON.stringify(point.counts),
    })),
  )
  downloadFileFromBlob(new Blob([from(rows).toCSV()], { type: 'text/csv' }), filename + '.csv')
}
</script>

<style scoped>
.distribution-card {
  min-height: 300px;
  min-width: 0;
}
</style>
