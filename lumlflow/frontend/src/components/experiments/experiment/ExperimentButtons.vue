<template>
  <div class="flex items-center gap-1">
    <LuiButton
      class="h-[43px]"
      severity="secondary"
      variant="text"
      :disabled="deleteDisabled"
      aria-label="Delete selected experiments"
      @click="onDelete"
    >
      <template #icon>
        <Trash2 :size="14" />
      </template>
    </LuiButton>
    <LuiButton
      class="h-[43px]"
      severity="secondary"
      variant="text"
      :disabled="settingsDisabled"
      aria-label="Edit selected experiments"
      @click="onSettings"
    >
      <template #icon>
        <Bolt :size="14" />
      </template>
    </LuiButton>
    <LuiButton
      class="h-[43px]"
      severity="secondary"
      variant="text"
      :disabled="compareDisabled"
      aria-label="Compare selected experiments"
      @click="onCompare"
    >
      <template #icon>
        <Repeat :size="14" />
      </template>
    </LuiButton>
  </div>
</template>

<script setup lang="ts">
import { LuiButton, useConfirm, useToast } from '@luml/lui'
import { Trash2, Bolt, Repeat } from '@lucide/vue'
import { computed } from 'vue'
import { deleteExperimentConfirmOptions } from '@/confirm/confirm'
import { useExperimentsStore } from '@/store/experiments'
import { errorToast } from '@/toasts'
import { useRouter } from 'vue-router'
import { ROUTE_NAMES } from '@/router/router.const'

const confirm = useConfirm()
const toast = useToast()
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

function onDelete() {
  const selectedExperiments = experimentsStore.selectedExperiments
  const ids = selectedExperiments.map((experiment) => experiment.id)
  confirm.require(
    deleteExperimentConfirmOptions(() => {
      onDeleteConfirm(ids)
    }, selectedExperiments),
  )
}

async function onDeleteConfirm(ids: string[]) {
  try {
    await experimentsStore.deleteExperiments(ids)
  } catch (error) {
    toast.add(errorToast(error))
  }
}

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
