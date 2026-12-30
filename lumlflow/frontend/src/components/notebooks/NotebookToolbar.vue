<template>
  <div class="toolbar" :class="{ 'toolbar--floating': !notebook }">
    <div class="toolbar-left">
      <NotebookCellCreator />
      <template v-if="notebook">
        <span class="toolbar-divider" />
        <CellRunButton v-if="selected" :slug="selected" toolbar class="toolbar-icon" />
        <span v-else v-tooltip.bottom="selectionHint('Run cell')" class="flex">
          <Button text severity="secondary" class="toolbar-icon" aria-label="Run cell" disabled>
            <template #icon><Play :size="16" /></template>
          </Button>
        </span>
        <Button
          text
          severity="secondary"
          :loading="isRerunning"
          :disabled="isRerunning"
          @click="onRerunLane()"
        >
          <FastForward :size="16" />
          Run all
        </Button>
        <span class="toolbar-divider" />
        <span
          v-for="action in cellActions"
          :key="action.label"
          v-tooltip.bottom="selectionHint(action.label)"
          class="flex"
        >
          <Button
            text
            severity="secondary"
            class="toolbar-icon"
            :aria-label="action.label"
            :disabled="!selected"
            @click="selected && action.command(selected)"
          >
            <template #icon><component :is="action.icon" :size="16" /></template>
          </Button>
        </span>
        <span class="toolbar-divider" />
        <Button
          v-tooltip.bottom="selected ? 'Go to Canvas' : 'Open the canvas'"
          text
          severity="secondary"
          class="toolbar-icon"
          aria-label="Go to Canvas"
          @click="flowStore.setViewMode('canvas')"
        >
          <template #icon><Workflow :size="16" /></template>
        </Button>
      </template>
    </div>
    <div class="toolbar-right">
      <Button
        v-if="isRerunning"
        variant="text"
        severity="danger"
        :loading="isStopping"
        :disabled="isStopping"
        @click="onStopSession"
      >
        <Pause :size="14" />
        Stop session
      </Button>
      <Button
        v-if="!notebook"
        variant="text"
        :loading="isRerunning"
        :disabled="isRerunning"
        @click="onRerunLane()"
      >
        <Play :size="14" />
        Rerun lane
      </Button>
    </div>
    <Dialog
      v-model:visible="askAboutDrafts"
      modal
      :draggable="false"
      :header="
        flowStore.drafts.size === 1
          ? '1 cell has unsaved changes'
          : `${flowStore.drafts.size} cells have unsaved changes`
      "
    >
      <template #footer>
        <Button label="Cancel" text severity="secondary" @click="askAboutDrafts = false" />
        <Button label="Run saved code" outlined @click="onRerunLane(false)" />
        <Button label="Save and run all" @click="onRerunLane(true)" />
      </template>
    </Dialog>
  </div>
</template>

<script setup lang="ts">
import { Copy, CopyPlus, FastForward, Pause, Play, Trash2, Workflow } from '@lucide/vue'
import { Button, Dialog } from 'primevue'
import { computed, ref } from 'vue'
import { useToast } from 'primevue/usetoast'
import { errorToast, successToast } from '@/toasts'
import { useFlowStore } from '@/store/flow'
import CellRunButton from './cell/CellRunButton.vue'
import { useCellActions } from '@/composables/useCellActions'
import NotebookCellCreator from '@/components/notebooks/cell/NotebookCellCreator.vue'

defineProps<{ notebook?: boolean }>()

const toast = useToast()

const flowStore = useFlowStore()
const selected = computed(() => flowStore.selectedCellId)
const { duplicateCell, confirmDelete } = useCellActions()
const cellActions = [
  { label: 'Duplicate cell', icon: CopyPlus, command: duplicateCell },
  { label: 'Copy code', icon: Copy, command: flowStore.copyCellCode },
  { label: 'Delete from this lane', icon: Trash2, command: confirmDelete },
]

function selectionHint(label: string) {
  return selected.value ? label : `${label}: select a cell first`
}

const isRerunning = ref(false)
const isStopping = ref(false)

const askAboutDrafts = ref(false)

async function onRerunLane(saveDrafts?: boolean) {
  if (saveDrafts === undefined && flowStore.hasUnsavedChanges) {
    askAboutDrafts.value = true
    return
  }
  askAboutDrafts.value = false
  isRerunning.value = true
  try {
    const result = await flowStore.runLane(saveDrafts)
    if (!result) return
    if (result.targets.length === 0) {
      toast.add(successToast('Nothing to rerun in this lane'))
    } else if (result.failed) {
      toast.add(errorToast(new Error(`\`${result.failed}\` failed to run`), 'Rerun failed'))
    } else if (result.unplanned.length > 0) {
      const reasons = result.unplanned.map(({ target, error }) => `\`${target}\`: ${error}`)
      toast.add(errorToast(new Error(reasons.join('\n')), 'Could not rerun'))
    } else if (result.abandoned) {
      toast.add(successToast('Rerun stopped before it finished', 'Stopped'))
    } else {
      toast.add(
        successToast(
          `Reran lane: ${result.executed.length} executed, ${result.cached.length} cached`,
        ),
      )
    }
  } catch (error) {
    toast.add(errorToast(error, 'Failed to rerun lane'))
  } finally {
    isRerunning.value = false
  }
}

async function onStopSession() {
  isStopping.value = true
  try {
    const result = await flowStore.stopSession()
    if (result.left === 0) {
      toast.add(successToast('Nothing was running on this lane'))
    } else if (result.stopped) {
      toast.add(successToast('Session stopped'))
    } else {
      toast.add(
        successToast(
          `Left the run — still awaited by ${result.awaiting} other lane${result.awaiting === 1 ? '' : 's'}`,
        ),
      )
    }
  } catch (error) {
    toast.add(errorToast(error, 'Failed to stop session'))
  } finally {
    isStopping.value = false
  }
}
</script>

<style scoped>
@reference "@/assets/css/index.css";

.toolbar {
  @apply flex items-center justify-between gap-2;
}

.toolbar-left {
  @apply flex items-center gap-1 flex-wrap;
}

.toolbar-right {
  @apply flex items-center gap-4;
}
.toolbar--floating .toolbar-left,
.toolbar--floating .toolbar-right {
  @apply pointer-events-auto bg-(--p-card-background) border border-surface rounded-lg shadow-(--p-card-shadow);
}
.toolbar-divider {
  @apply w-px h-5 mx-2 bg-(--p-content-border-color);
}
.toolbar-icon {
  @apply w-9! h-9! p-0!;
}
</style>
