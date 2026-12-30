<template>
  <div class="wrapper">
    <NotebookCell
      v-for="cell in cells"
      :key="cell.asset.id"
      class="doc-cell"
      :class="[`doc-cell--${cell.state}`, { 'doc-cell--selected': cell.asset.id === selectedCellId, 'doc-cell--unsaved': !!drafts[cell.slug] }]"
      :title="cell.asset.name"
      :icon="NOTEBOOK_ASSET_ICONS[cell.asset.type]"
      :cost-seconds="cell.cost_seconds"
      :state="cell.state"
      :causes="cell.causes"
      :reused="cell.reused"
      :cell="cell"
      :live="liveStates[cell.slug] ?? null"
      :menu-open="cell.slug === menuOpenFor"
    >
      <NotebookDocBody
        :cell="cell"
        :note="notes[cell.slug] ?? null"
        :running="liveStates[cell.slug]?.kind === 'running'"
        :draft="drafts[cell.slug] ?? null"
      />
    </NotebookCell>
  </div>
</template>

<script setup lang="ts">
import { computed } from 'vue'
import NotebookCell from '@/blocks/NotebookCell/NotebookCell.vue'
import {
  NOTEBOOK_ASSET_ICONS,
  type CellLiveState,
  type NotebookAsset,
  type NotebookCellData,
} from '@/blocks/NotebookCell/cell'
import type { CodeDraft } from '../fixtures'
import NotebookDocBody from './NotebookDocBody.vue'

// Props mirror what the app reads from the flow store: `cells`, `notebookCells` (here
// `assets`, in notebook order), `selectedCellId` and `cellLiveStates`.
type Props = {
  cells: NotebookCellData[]
  assets: NotebookAsset[]
  /** Markdown of the note cells by slug; the app reads `cell.note`. */
  notes?: Record<string, string>
  selectedCellId?: string | null
  liveStates?: Record<string, CellLiveState>
  /** Code changed and not saved, by slug (the app keeps the draft per cell). */
  drafts?: Record<string, CodeDraft>
  /** The cell whose ⋮ menu is open. */
  menuOpenFor?: string | null
  /** The app sizes the sheet to the window below the notebook header. */
  height?: string
}

const props = withDefaults(defineProps<Props>(), {
  notes: () => ({}),
  selectedCellId: null,
  liveStates: () => ({}),
  drafts: () => ({}),
  menuOpenFor: null,
  height: 'calc(100vh - 185px)',
})

const cells = computed(() => {
  const bySlug = new Map(props.cells.map((cell) => [cell.slug, cell]))
  return props.assets.flatMap((asset) => {
    const cell = bySlug.get(asset.id)
    return cell ? [{ asset, ...cell }] : []
  })
})
</script>

<style scoped>
/* One sheet: the cells read as a single document, not as separate cards. */
.wrapper {
  height: v-bind('props.height');
  overflow-y: auto;
  scrollbar-gutter: stable;
  background: var(--p-card-background);
  border: 1px solid var(--p-content-border-color);
  border-radius: 8px;
  padding: 8px 0;
}

/* A document cell: no card, no header bar, no footer bar. The state sits in the left
   margin as a dot and a coloured rule. */
.wrapper .doc-cell {
  position: relative;
  overflow: visible;
  background: transparent;
  border: 0;
  border-left: 3px solid transparent;
  border-radius: 0;
  box-shadow: none;
  padding: 8px 12px 8px 40px;
}
.wrapper .doc-cell::after {
  content: '';
  position: absolute;
  left: 16px;
  top: 17px;
  width: 8px;
  height: 8px;
  border-radius: 50%;
  background: var(--p-badge-success-background);
}
.wrapper .doc-cell--unsynced::after {
  background: var(--p-badge-warn-background);
}
.wrapper .doc-cell--failed::after {
  background: var(--p-badge-danger-background);
}
.wrapper .doc-cell--unmaterialized::after {
  background: transparent;
  border: 1px dashed var(--p-text-muted-color);
}
.wrapper .doc-cell--unsynced {
  border-left-color: var(--p-badge-warn-background);
}
.wrapper .doc-cell--failed {
  border-left-color: var(--p-badge-danger-background);
}
.wrapper .doc-cell--selected {
  border-left-color: var(--p-primary-color);
}
/* A full-width rule between cells. */
.wrapper .doc-cell + .doc-cell {
  border-top: 1px solid var(--p-content-border-color);
  margin-top: 8px;
}

/* Header: the name and the run time on one line, no type icon. */
.wrapper .doc-cell :deep(.header-left) {
  min-height: 26px;
}
.wrapper .doc-cell :deep(.header-icon) {
  display: none;
}
.wrapper .doc-cell :deep(.header-text) {
  display: flex;
  align-items: baseline;
  gap: 8px;
}
.wrapper .doc-cell :deep(.cell-title) {
  font-size: 15px;
  font-weight: 600;
  line-height: 26px;
  color: var(--p-text-color);
}
.wrapper .doc-cell :deep(.cost) {
  font-size: 11px;
}
.wrapper .doc-cell :deep(.menu-button) {
  width: 26px;
  height: 26px;
  border-color: transparent;
}
.wrapper .doc-cell :deep(.live-body) {
  padding: 8px 0 0;
  overflow: visible;
  min-width: 0;
}
.wrapper .doc-cell--unsynced :deep(.doc-out) {
  opacity: 0.55;
}

/* The state row shows only when there is something to say. Run lives left of the code. */
.wrapper .doc-cell--synced :deep(.footer) {
  display: none;
}
.wrapper .doc-cell :deep(.footer) {
  margin-top: 8px;
  font-size: 12px;
}
.wrapper .doc-cell :deep(.state-label) {
  font-size: 12px;
  margin: 0;
}
.wrapper .doc-cell--failed :deep(.state-label) {
  color: var(--p-message-error-color);
}
.wrapper .doc-cell--failed :deep(.state-icon) {
  stroke: var(--p-message-error-color);
}
.wrapper .doc-cell :deep(.run-button) {
  display: none;
}
/* Unsaved code: "Unsaved changes" takes the place of the state row. */
.wrapper .doc-cell--unsaved :deep(.footer) {
  display: none;
}
</style>
