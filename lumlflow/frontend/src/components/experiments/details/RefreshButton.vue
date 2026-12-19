<template>
  <LuiButton
    v-if="showRefreshButton"
    aria-label="Refresh experiment"
    variant="outlined"
    severity="secondary"
    class="w-9 h-10"
    :loading="loading"
    @click="refresh"
  >
    <template #icon>
      <RotateCcw :size="14" color="var(--p-button-outlined-plain-color)" />
    </template>
  </LuiButton>
</template>

<script setup lang="ts">
import { LuiButton, useToast } from '@luml/lui'
import { RotateCcw } from '@lucide/vue'
import { useRoute } from 'vue-router'
import { computed, ref } from 'vue'
import { errorToast } from '@/toasts'
import { useExperimentStore } from '@/store/experiment'
import { useDynamicMetricsStore, useTraceStore, useEvalsStore } from '@luml/experiments'
import { ROUTE_NAMES } from '@/router/router.const'

const route = useRoute()
const toast = useToast()
const experimentStore = useExperimentStore()
const dynamicMetricsStore = useDynamicMetricsStore()
const tracesStore = useTraceStore()
const evalsStore = useEvalsStore()

const loading = ref(false)

const experimentId = computed(() => route.params.experimentId as string)

const showRefreshButton = computed(() => {
  return experimentStore.experiment?.status === 'active'
})

const refresh = async () => {
  try {
    loading.value = true
    await refreshExperimentData()
  } catch (error) {
    toast.add(errorToast(error))
  } finally {
    loading.value = false
  }
}

async function refreshExperimentData() {
  await experimentStore.fetchExperiment(experimentId.value)
  if (route.name === ROUTE_NAMES.EXPERIMENT_METRICS) {
    const failure = (await dynamicMetricsStore.refresh([experimentId.value])).get(
      experimentId.value,
    )
    if (failure) toast.add(errorToast(null, failure.message))
  }
  if (route.name === ROUTE_NAMES.EXPERIMENT_TRACES) {
    await tracesStore.refresh()
  }
  if (route.name === ROUTE_NAMES.EXPERIMENT_EVALS) {
    await evalsStore.refresh()
  }
}
</script>

<style scoped></style>
