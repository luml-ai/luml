<template>
  <ExperimentSettings
    v-if="experimentsStore.editableExperiment"
    :key="experimentsStore.editableExperiment.id"
    kind="experiment"
    :record="experimentsStore.editableExperiment"
    :save="experimentsStore.updateExperiment"
    @close="experimentsStore.setEditableExperiment(null)"
    @delete="onDelete"
  />
</template>

<script setup lang="ts">
import ExperimentSettings from '@/forms/ExperimentSettings.vue'
import { useExperimentsStore } from '@/store/experiments'
import { useDeleteExperiments } from '@/hooks/useDeleteExperiments'

const experimentsStore = useExperimentsStore()
const confirmDelete = useDeleteExperiments()

function onDelete() {
  const experiment = experimentsStore.editableExperiment
  if (experiment) confirmDelete([experiment])
}
</script>
