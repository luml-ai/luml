<template>
  <div class="flex items-center gap-1">
    <Button
      severity="secondary"
      variant="text"
      :disabled="deleteDisabled"
      @click="onDelete(experimentsStore.selectedExperiments)"
    >
      <template #icon>
        <Trash2 :size="14" />
      </template>
    </Button>
    <Button severity="secondary" variant="text" :disabled="settingsDisabled" @click="onSettings">
      <template #icon>
        <Bolt :size="14" />
      </template>
    </Button>
    <Button severity="secondary" variant="text" :disabled="compareDisabled" @click="onCompare">
      <template #icon>
        <Repeat :size="14" />
      </template>
    </Button>
  </div>
</template>

<script setup lang="ts">
import { Button } from 'primevue'
import { Trash2, Bolt, Repeat } from '@lucide/vue'
import { computed } from 'vue'
import { useDeleteExperiments } from '@/hooks/useDeleteExperiments'
import { useExperimentsStore } from '@/store/experiments'
import { useRouter } from 'vue-router'
import { ROUTE_NAMES } from '@/router/router.const'

const onDelete = useDeleteExperiments()
const experimentsStore = useExperimentsStore()
const router = useRouter()

const deleteDisabled = computed(() => {
  return experimentsStore.selectedExperiments.length === 0
})

const settingsDisabled = computed(() => {
  return experimentsStore.selectedExperiments.length !== 1
})

const compareDisabled = computed(() => {
  return experimentsStore.selectedExperiments.length < 2
})

function onSettings() {
  const experiment = experimentsStore.selectedExperiments[0]
  if (!experiment) throw new Error('Experiment not found')
  experimentsStore.setEditableExperiment(experiment)
}

function onCompare() {
  const experimentsIds = experimentsStore.selectedExperiments.map((experiment) => experiment.id)
  router.push({ name: ROUTE_NAMES.EXPERIMENTS_COMPARISON, query: { ids: experimentsIds } })
}
</script>

<style scoped></style>
