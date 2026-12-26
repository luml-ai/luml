<template>
  <template v-if="loading">
    <Skeleton height="49px" class="mb-2"></Skeleton>
    <Skeleton height="27px" class="mb-2"></Skeleton>
    <Skeleton height="49px" class="mb-4"></Skeleton>
    <Skeleton class="h-[calc(100vh-250px)]" height="calc(100vh-250px)"></Skeleton>
  </template>

  <div v-else-if="experimentStore.experiment" class="flex flex-col flex-1">
    <DetailsBreadcrumbs
      :group-name="experimentStore.experiment.group_name ?? ''"
      :group-id="groupId"
      :experiment-name="experimentStore.experiment.name"
      :experiment-id="experimentId"
    />
    <div class="flex gap-2 items-center">
      <RefreshButton />
      <h1 class="text-2xl font-medium pt-2 mb-2">{{ experimentStore.experiment.name }}</h1>
      <template v-if="status?.running">
        <Tag value="Running" severity="info" />
        <span v-if="status.last_step !== null" class="live-note">
          Step {{ status.last_step }} · panels update as new steps arrive
        </span>
      </template>
      <span v-else-if="status?.status === 'active'" class="live-note">Not responding</span>
      <span v-else-if="status?.logged_size" class="live-note">{{ status.logged_size }} logged</span>
    </div>
    <RerunNote v-if="experimentStore.experiment.rerun" :rerun="experimentStore.experiment.rerun" />
    <DetailsTabs class="mb-4" />
    <Message
      v-if="route.name === ROUTE_NAMES.EXPERIMENT_METRICS && status?.running && status.per_day"
      severity="warn"
      class="heavy-warning"
      :pt="{ text: { class: 'flex items-center w-full justify-between' } }"
    >
      <div class="heavy-text">
        <span class="font-medium"
          >This experiment is growing by about {{ status.per_day }} a day</span
        >
        <span v-if="status.layers">
          Distributions are logged at every step for {{ status.layers }}
          {{ status.layers === 1 ? 'layer' : 'layers' }}. They take
          {{ status.distribution_size }} so far. Log them every N steps, or only for the layers you
          need, to keep the experiment small.
        </span>
        <span v-else
          >Log fewer samples or log them every N steps to keep the experiment small.</span
        >
      </div>
      <Button
        as="a"
        href="https://docs.luml.ai/sdk/experiments/tracker/#how-to-log-less"
        target="_blank"
        rel="noopener noreferrer"
        label="How to log less"
        variant="text"
        size="small"
        class="ml-3 shrink-0"
      />
    </Message>
    <RouterView />
    <TracesDialog
      :visible="!!evalsStore.currentEvalData"
      :models-info="modelsInfo"
      @update:visible="evalsStore.resetCurrentEvalData"
    ></TracesDialog>
    <TraceDialog
      v-if="!!evalsStore.selectedTrace"
      :visible="!!evalsStore.selectedTrace"
      :tree="evalsStore.selectedTrace.tree"
      :count="evalsStore.selectedTrace.count"
      :max-span-time="evalsStore.selectedTrace.maxTime || 0"
      :min-span-time="evalsStore.selectedTrace.minTime || 0"
      :artifact-id="String(route.params.experimentId)"
      :trace-id="evalsStore.selectedTrace.traceId"
      @update:visible="onTraceVisibleUpdate"
    ></TraceDialog>
  </div>
  <div v-else>Experiment not found...</div>
</template>

<script setup lang="ts">
import { useRoute } from 'vue-router'
import { ROUTE_NAMES } from '@/router/router.const'
import { useLivePanels } from '@/hooks/useLivePanels'
import { computed, onBeforeMount, onUnmounted, ref, toRef, watch } from 'vue'
import { useExperimentStore } from '@/store/experiment'
import { useToast, Skeleton, Button, Message, Tag } from 'primevue'
import { errorToast } from '@/toasts'
import { useExperimentProvider } from '@/hooks/useExperimentProvider'
import {
  useEvalsStore,
  TracesDialog,
  TraceDialog,
  type ModelsInfo,
  useAnnotationsStore,
} from '@luml/experiments'
import { useThemeStore } from '@/store/theme'
import { provideTheme } from '@luml/experiments'
import DetailsBreadcrumbs from '@/components/experiments/details/DetailsBreadcrumbs.vue'
import DetailsTabs from '@/components/experiments/details/DetailsTabs.vue'
import type { Experiment } from '@/store/experiments/experiments.interface'
import RefreshButton from '@/components/experiments/details/RefreshButton.vue'
import RerunNote from '@/components/experiments/details/RerunNote.vue'

const route = useRoute()
const toast = useToast()
const experimentStore = useExperimentStore()
const status = useLivePanels(() => (experimentStore.experiment ? [experimentStore.experiment] : []))
const evalsStore = useEvalsStore()
const { provider, createProvider, resetProvider } = useExperimentProvider()
const themeStore = useThemeStore()
const annotationsStore = useAnnotationsStore()

provideTheme(toRef(themeStore, 'theme'))

const loading = ref(true)

const groupId = computed(() => route.params.groupId as string)

const experimentId = computed(() => route.params.experimentId as string)

const modelsInfo = computed<ModelsInfo>(() => {
  if (!experimentStore.experiment) return {}
  return {
    [experimentStore.experiment.id]: {
      name: experimentStore.experiment.name,
      color: 'var(--p-primary-color)',
    },
  }
})

async function fetchData(experimentId: string) {
  try {
    loading.value = true
    await experimentStore.fetchExperiment(experimentId)
  } catch (error) {
    toast.add(errorToast(error))
  } finally {
    loading.value = false
  }
}

function onTraceVisibleUpdate(value: boolean | undefined) {
  if (!value) {
    evalsStore.resetSelectedTrace()
  }
}

async function onExperimentChange(
  experiment: Experiment | null,
  oldExperiment?: Experiment | null,
) {
  if (oldExperiment?.id === experiment?.id) return
  try {
    if (experiment) await createProvider([experiment])
    else resetProvider()
  } catch (error) {
    toast.add(errorToast(error))
    resetProvider()
  }
}

watch(
  experimentId,
  (experimentId) => {
    if (experimentId) fetchData(experimentId)
  },
  { immediate: true },
)

watch(
  () => experimentStore.experiment,
  (val, oldValue) => onExperimentChange(val, oldValue),
  {
    immediate: true,
  },
)

watch(
  provider,
  (val) => {
    if (val) evalsStore.setProvider(val)
    else evalsStore.resetProvider()
  },
  {
    immediate: true,
  },
)

onBeforeMount(() => {
  annotationsStore.allowEdit()
})

onUnmounted(() => {
  experimentStore.resetExperiment()
  resetProvider()
})
</script>

<style scoped>
.live-note {
  font-size: 14px;
  color: var(--p-text-muted-color);
}

.heavy-warning {
  margin: 1px 1px 1rem;
}

.heavy-text {
  display: flex;
  flex-direction: column;
  gap: 2px;
  font-size: 14px;
}
</style>
