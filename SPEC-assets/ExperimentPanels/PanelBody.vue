<template>
  <!-- Nothing to draw yet, or nothing could be read: as MetricBucketPlot in luml, for every kind. -->
  <div v-if="panel.status === 'loading'" class="state">
    <ProgressSpinner style="width: 48px; height: 48px" />
  </div>
  <div v-else-if="panel.status === 'failed'" class="state">Data could not be loaded.</div>
  <PanelChart
    v-else-if="panel.kind === 'chart'"
    :metrics="[{ name: panel.name, series: panel.series }, ...(panel.added ?? [])]"
    :models-info="modelsInfo"
    :settings="chartSettings"
    :log-scale="panel.logScale"
    :time-only="panel.timeOnly"
    :checkpoints="checkpoints"
    :rerun-of="rerunOf"
  />
  <DistributionPanelBody v-else-if="panel.kind === 'distribution'" :panel="panel" :models-info="modelsInfo" />
  <MediaPanelBody v-else :panel="panel" :models-info="modelsInfo" />
</template>

<script setup lang="ts">
import { ProgressSpinner } from '@/ui'
import type { ModelsInfo } from '@/blocks/DynamicMetrics/DynamicMetrics.vue'
import DistributionPanelBody from './DistributionPanelBody.vue'
import MediaPanelBody from './MediaPanelBody.vue'
import PanelChart from './PanelChart.vue'
import { DEFAULT_CHART_SETTINGS, type ChartSettings, type Panel } from './panels'

type Props = {
  panel: Panel
  modelsInfo: ModelsInfo
  chartSettings?: ChartSettings
  /** Steps that have a checkpoint, marked on line charts (product:PROP-005 B-62). */
  checkpoints?: number[]
  /** A re-run: the experiment and the step its copied points come from. */
  rerunOf?: { name: string; step: number }
}

withDefaults(defineProps<Props>(), { chartSettings: () => DEFAULT_CHART_SETTINGS, checkpoints: () => [], rerunOf: undefined })
</script>

<style scoped>
.state {
  height: 200px;
  display: flex;
  align-items: center;
  justify-content: center;
  font-size: 14px;
  color: var(--p-text-muted-color);
}
</style>
