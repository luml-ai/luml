<template>
  <div class="flex flex-col gap-4">
    <ExperimentStatusNotices :statuses="dynamicMetricsStore.statuses" :models-info="modelsInfo" />
    <ExperimentPanels
      :models-info="modelsInfo"
      :show-title="false"
      :panel-source="source"
      :experiment-url="experimentUrl"
      @rerun="selectedStep = $event.step"
    />
  </div>
  <Dialog
    v-if="selected"
    visible
    modal
    header="Re-run from this checkpoint"
    class="w-[min(42rem,95vw)]"
    @update:visible="selectedStep = undefined"
  >
    <p class="mb-3">
      Run this code in your training script to start a new experiment at step
      {{ (selected.step + 1).toLocaleString('en-US') }}.
    </p>
    <CopyBlock :value="rerunCode(selected)" label="Copy code" />
  </Dialog>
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
import { computed, ref } from 'vue'
import { useRouter } from 'vue-router'
import { Button, Dialog } from 'primevue'
import { BookOpen } from '@lucide/vue'
import { panelSource } from '@/api/panelLayout'
import CopyBlock from '@/components/ui/CopyBlock.vue'
import { ROUTE_NAMES } from '@/router/router.const'
import { useExperimentStore } from '@/store/experiment'
import {
  type Checkpoint,
  ExperimentPanels,
  ExperimentStatusNotices,
  useDynamicMetricsStore,
} from '@luml/experiments'

const experimentStore = useExperimentStore()
const router = useRouter()
const dynamicMetricsStore = useDynamicMetricsStore()

const id = computed(() => experimentStore.experiment?.id)
const source = computed(() => (id.value ? panelSource('experiments', id.value) : undefined))
const checkpoints = computed(() =>
  id.value ? dynamicMetricsStore.catalogs?.catalogs.get(id.value)?.checkpoints : undefined,
)
const selectedStep = ref<number>()
const selected = computed(() =>
  checkpoints.value?.find((c) => c.step === selectedStep.value && c.exists !== false),
)

function experimentUrl(experimentId: string, groupId: string) {
  return router.resolve({ name: ROUTE_NAMES.EXPERIMENT_METRICS, params: { experimentId, groupId } })
    .href
}

function rerunCode(checkpoint: Checkpoint) {
  const start = `ckpt = tracker.resume_from(${JSON.stringify(id.value)}, step=${checkpoint.step})`
  if (checkpoint.format === 'torch') {
    return `${start}\nstate = ckpt.load()\nmodel.load_state_dict(state["model"])\noptimizer.load_state_dict(state["optimizer"])`
  }
  if (checkpoint.format === 'keras') return `${start}\nmodel = ckpt.load()`
  return `${start}\n# Load the training state from ckpt.path with your own loader.`
}

// The catalog, not `dynamic_params`, says which metrics exist: it is read with the charts.
const empty = computed(
  () =>
    !dynamicMetricsStore.loading &&
    dynamicMetricsStore.catalogs !== null &&
    dynamicMetricsStore.catalogs.errors.size === 0 &&
    dynamicMetricsStore.metricsNames.length === 0 &&
    !checkpoints.value?.length,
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
