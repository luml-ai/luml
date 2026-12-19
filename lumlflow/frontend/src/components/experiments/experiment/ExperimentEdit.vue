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
import { useConfirm, useToast } from '@luml/lui'
import ExperimentSettings from '@/forms/ExperimentSettings.vue'
import { useExperimentsStore } from '@/store/experiments'
import { deleteExperimentConfirmOptions } from '@/confirm/confirm'
import { errorToast } from '@/toasts'

const experimentsStore = useExperimentsStore()
const confirm = useConfirm()
const toast = useToast()

function onDelete() {
  const experiment = experimentsStore.editableExperiment
  if (!experiment) return
  confirm.require(deleteExperimentConfirmOptions(onDeleteConfirm, [experiment]))
}

async function onDeleteConfirm() {
  if (!experimentsStore.editableExperiment) return
  try {
    await experimentsStore.deleteExperiments([experimentsStore.editableExperiment.id])
  } catch (error) {
    toast.add(errorToast(error))
  }
}
</script>
