<template>
  <div class="flex flex-col gap-4">
    <ExperimentStatusNotices :statuses="dynamicMetricsStore.statuses" :models-info="modelsInfo" />
    <ExperimentPanels :models-info="modelsInfo" :show-title="false" :panel-source="source" />
  </div>
  <div v-if="empty" class="empty-message">
    <span>No metrics found in this experiment</span>
    <span class="empty-hint"
      >Numbers, images, audio, video and distributions logged per step show up here as panels.</span
    >
    <Button
      as="a"
      label="How to log them"
      variant="text"
      size="small"
      href="https://docs.luml.ai/sdk/experiments/tracker/#logging-media"
      target="_blank"
      rel="noopener noreferrer"
    >
      <template #icon><BookOpen :size="14" /></template>
    </Button>
  </div>
</template>

<script setup lang="ts">
import { computed } from 'vue'
import { Button } from 'primevue'
import { BookOpen } from '@lucide/vue'
import { panelSource } from '@/api/panelLayout'
import { useExperimentStore } from '@/store/experiment'
import {
  ExperimentPanels,
  ExperimentStatusNotices,
  useDynamicMetricsStore,
} from '@luml/experiments'

const experimentStore = useExperimentStore()
const dynamicMetricsStore = useDynamicMetricsStore()

const id = computed(() => experimentStore.experiment?.id)
const source = computed(() => (id.value ? panelSource('experiments', id.value) : undefined))

// The catalog, not `dynamic_params`, says which metrics exist: it is read with the charts.
const empty = computed(
  () =>
    !dynamicMetricsStore.loading &&
    dynamicMetricsStore.catalogs !== null &&
    dynamicMetricsStore.catalogs.errors.size === 0 &&
    dynamicMetricsStore.metricsNames.length === 0,
)

const modelsInfo = computed(() => {
  if (!experimentStore.experiment) return {}
  return {
    [experimentStore.experiment.id]: {
      name: experimentStore.experiment.name,
      color: 'var(--p-primary-color)',
    },
  }
})
</script>

<style scoped>
.empty-message {
  font-size: 16px;
  color: var(--p-form-field-float-label-color);
  text-align: center;
  padding: 20px;
  flex: 1 1 auto;
  display: flex;
  flex-direction: column;
  gap: 8px;
  align-items: center;
  justify-content: center;
}
.empty-hint {
  font-size: 14px;
}
</style>
