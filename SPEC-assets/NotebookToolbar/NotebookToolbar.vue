<template>
  <div class="toolbar" :class="{ 'toolbar--floating': viewMode === 'canvas' }">
    <div class="toolbar-left">
      <NotebookCellCreator :dialog-open="cellDialogOpen" />
      <template v-if="viewMode === 'notebook'">
        <span class="toolbar-divider" />
        <span v-tooltip.bottom="selectionHint('Run cell')" class="tip">
          <Button
            variant="text"
            severity="secondary"
            class="toolbar-icon"
            aria-label="Run cell"
            :disabled="!selectedCellId || cellRunning"
            :loading="cellRunning"
          >
            <template #icon>
              <Play :size="16" />
            </template>
          </Button>
        </span>
        <Button variant="text" severity="secondary" :loading="rerunning" :disabled="rerunning">
          <FastForward :size="16" />
          Run all
        </Button>
        <span class="toolbar-divider" />
        <span v-tooltip.bottom="selectionHint('Duplicate cell')" class="tip">
          <Button variant="text" severity="secondary" class="toolbar-icon" aria-label="Duplicate cell" :disabled="!selectedCellId">
            <template #icon>
              <CopyPlus :size="16" />
            </template>
          </Button>
        </span>
        <span v-tooltip.bottom="selectionHint('Copy code')" class="tip">
          <Button variant="text" severity="secondary" class="toolbar-icon" aria-label="Copy code" :disabled="!selectedCellId">
            <template #icon>
              <Copy :size="16" />
            </template>
          </Button>
        </span>
        <span v-tooltip.bottom="selectionHint('Delete from this lane')" class="tip">
          <Button
            variant="text"
            severity="secondary"
            class="toolbar-icon"
            aria-label="Delete from this lane"
            :disabled="!selectedCellId"
          >
            <template #icon>
              <Trash2 :size="16" />
            </template>
          </Button>
        </span>
        <span class="toolbar-divider" />
        <span v-tooltip.bottom="selectedCellId ? 'Go to Canvas' : 'Open the canvas'" class="tip">
          <Button variant="text" severity="secondary" class="toolbar-icon" aria-label="Go to Canvas">
            <template #icon>
              <Workflow :size="16" />
            </template>
          </Button>
        </span>
      </template>
    </div>
    <div class="toolbar-right">
      <Button v-if="rerunning" variant="text" severity="danger">
        <Pause :size="14" />
        Stop session
      </Button>
      <Button v-if="viewMode === 'canvas'" variant="text" :loading="rerunning" :disabled="rerunning">
        <Play :size="14" />
        Rerun lane
      </Button>
    </div>
  </div>
</template>

<script setup lang="ts">
import { Copy, CopyPlus, FastForward, Pause, Play, Trash2, Workflow } from 'lucide-vue-next'
import { Button } from '@/ui'
import NotebookCellCreator from '@/blocks/NotebookCellCreator/NotebookCellCreator.vue'

type Props = {
  /** The app reads it from the flow store; the notebook view gets the cell actions. */
  viewMode?: 'notebook' | 'canvas'
  /** The selected cell: Run, Duplicate, Copy and Delete act on it and are disabled without one. */
  selectedCellId?: string | null
  /** "Run all" or "Rerun lane" was clicked and the run is going. */
  rerunning?: boolean
  /** The selected cell runs: its Run button spins. */
  cellRunning?: boolean
  cellDialogOpen?: boolean
}

const props = withDefaults(defineProps<Props>(), {
  viewMode: 'notebook',
  selectedCellId: null,
  rerunning: false,
  cellRunning: false,
  cellDialogOpen: false,
})

// Cell actions need a cell: the tooltip says so while none is selected.
function selectionHint(label: string): string {
  return props.selectedCellId ? label : `${label}: select a cell first`
}
</script>

<style scoped>
.toolbar {
  display: flex;
  align-items: center;
  justify-content: space-between;
  gap: 0.5rem;
}
.toolbar-left {
  display: flex;
  align-items: center;
  gap: 0.25rem;
}
.toolbar-right {
  display: flex;
  align-items: center;
  gap: 1rem;
}
/* Canvas: the canvas fills the page and the two button groups float over it as cards. */
.toolbar--floating .toolbar-left,
.toolbar--floating .toolbar-right {
  background: var(--p-card-background);
  border: 1px solid var(--p-content-border-color);
  border-radius: 8px;
  box-shadow: var(--p-card-shadow);
}
.toolbar--floating .toolbar-right:empty {
  display: none;
}
.toolbar-divider {
  width: 1px;
  height: 1.25rem;
  margin: 0 0.5rem;
  background-color: var(--p-content-border-color);
}
.tip {
  display: flex;
}
.toolbar-icon {
  width: 2.25rem !important;
  height: 2.25rem !important;
  padding: 0 !important;
}
</style>
