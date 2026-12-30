<template>
  <div class="cell-node-frame">
    <NotebookCell
      class="cell-node"
      :class="[`cell-node--${width}`, { 'cell-node--selected': isSelected, 'cell-node--sized': size !== null, 'cell-node--failed': cell.state === 'failed', 'cell-node--unsaved': !!draft }]"
      :style="size ? { width: `${size.width}px`, height: `${size.height}px` } : undefined"
      :title="asset.name"
      :icon="NOTEBOOK_ASSET_ICONS[asset.type]"
      :cost-seconds="cell.cost_seconds"
      :state="cell.state"
      :causes="cell.causes"
      :reused="cell.reused"
      :cell="cell"
      :live="live"
      view-mode="canvas"
      :menu-open="menuOpen"
    >
      <NotebookCellTabList v-model:value="activeTab" :tabs="tabs" class="tabs" />
      <NotebookRunnableCode
        v-if="activeTab === CODE_TAB_ID"
        :slug="cell.slug"
        :source="draft?.source ?? cell.source"
        :running="live?.kind === 'running'"
        :dirty="!!draft"
        :changed-lines="draft?.changedLines"
      />
      <NotebookLogs v-else-if="activeTab === LOGS_TAB_ID" :logs="cell.logs" />
      <CellTable v-else-if="table" :block="table" :fill="size !== null" />
      <CellOutputTabContent v-else :content="content" compact />
    </NotebookCell>
    <UnsavedStateRow v-if="draft" class="unsaved-row" :slug="cell.slug" run :running="live?.kind === 'running'" />
    <div class="resize-handle" role="separator" aria-label="Resize cell" title="Drag to resize · double-click to reset" />
  </div>
</template>

<script setup lang="ts">
import { computed, ref } from 'vue'
import NotebookCellTabList from '@/ui/NotebookCellTabList.vue'
import CellOutputTabContent from '@/components/CellOutputTabContent/CellOutputTabContent.vue'
import NotebookCell from '@/blocks/NotebookCell/NotebookCell.vue'
import NotebookLogs from '@/blocks/NotebookCell/NotebookLogs.vue'
import {
  CODE_TAB_ID,
  LOGS_TAB_ID,
  NOTEBOOK_ASSET_ICONS,
  OUTPUT_TAB_PREFIX,
  cellTabs,
  outputContent,
  type CellLiveState,
  type NotebookAsset,
  type NotebookCellData,
} from '@/blocks/NotebookCell/cell'
import NotebookRunnableCode from '../NotebookRunnableCode/NotebookRunnableCode.vue'
import UnsavedStateRow from '../NotebookRunnableCode/UnsavedStateRow.vue'
import type { CodeDraft } from '../fixtures'
import CellTable from '../CellTable/CellTable.vue'
import { singleTable } from '../CellTable/table'

type Props = {
  asset: NotebookAsset
  cell: NotebookCellData
  isSelected?: boolean
  live?: CellLiveState | null
  /** Tab open at first; the app opens the first one (the first output, else Code). */
  initialTab?: string
  menuOpen?: boolean
  /** A size the user dragged the grey corner to (for this session); null: the default size. */
  size?: { width: number; height: number } | null
  /** The code was changed and not saved: the draft is in the editor, and "Unsaved changes"
   *  takes the place of the state row on every tab. */
  draft?: CodeDraft | null
}

const props = withDefaults(defineProps<Props>(), { live: null, initialTab: undefined, size: null, draft: null })

const tabs = computed(() => cellTabs(props.cell))
const activeTab = ref<string>(props.initialTab ?? tabs.value[0]?.id ?? CODE_TAB_ID)

const content = computed(() => outputContent(props.cell, activeTab.value.slice(OUTPUT_TAB_PREFIX.length)))

// A card keeps one size whichever tab is open: never smaller than with the code open, and wide
// from the start when one of its outputs is a table or a chart (a model is a short list).
const width = computed(() => (Object.values(props.cell.kinds).some((kind) => kind !== 'model') ? 'wide' : 'code'))

// An output that is one table: six rows at the default size, all the height left once resized.
const table = computed(() => singleTable(content.value))
</script>

<style scoped>
.cell-node-frame {
  position: relative;
}
/* The card hugs its content; only the content inside scrolls, once. */
.cell-node-frame .cell-node {
  min-height: 428px;
  max-height: 620px;
  padding: 0.75rem;
}
.cell-node-frame .cell-node--code {
  width: 640px;
}
.cell-node-frame .cell-node--wide {
  width: 880px;
}
.cell-node-frame .cell-node--selected {
  border-color: var(--p-primary-color);
}
/* A card the user resized takes exactly that size; a table fills the height left. */
.cell-node-frame .cell-node--sized {
  min-height: 0;
  max-height: none;
}
.cell-node :deep(.live-body) {
  padding: 0.75rem 0;
}
.cell-node--sized :deep(.live-body) {
  display: flex;
  flex-direction: column;
}
/* Header: the type icon, the name and the run time on one line (`NotebookCellHeader.vue`,
   `.title-row`; the same header as the notebook view, which hides the icon). */
.cell-node :deep(.header-left) {
  gap: 0.375rem;
}
.cell-node :deep(.header-icon) {
  margin-top: 0;
}
.cell-node :deep(.header-text) {
  display: flex;
  align-items: center;
  gap: 0.5rem;
  min-width: 0;
}
.cell-node :deep(.cost) {
  flex-shrink: 0;
}
/* A failed cell's state is red: icon and label (`NotebookCellFooter.vue`). */
.cell-node--failed :deep(.state-icon) {
  stroke: var(--p-message-error-color);
}
.cell-node--failed :deep(.state-label) {
  color: var(--p-message-error-color);
}
/* Unsaved code: the state row keeps its place (and the card its size), "Unsaved changes" is
   drawn over it. */
.cell-node--unsaved :deep(.footer) {
  visibility: hidden;
}
.unsaved-row {
  position: absolute;
  left: 0.75rem;
  right: 0.75rem;
  bottom: 0.75rem;
}
.tabs {
  margin-bottom: 0.75rem;
  flex-shrink: 0;
}
/* The grey corner a card is resized by. */
.resize-handle {
  position: absolute;
  right: 0;
  bottom: 0;
  width: 1rem;
  height: 1rem;
  cursor: nwse-resize;
  border-bottom-right-radius: 0.5rem;
  background: linear-gradient(135deg, transparent 50%, var(--p-surface-300) 50%, var(--p-surface-300) 100%);
  opacity: 0.8;
}
.resize-handle:hover {
  background: linear-gradient(135deg, transparent 50%, var(--p-surface-400) 50%, var(--p-surface-400) 100%);
  opacity: 1;
}
</style>
