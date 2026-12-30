<template>
  <MainTemplate class="flow-flush">
    <div class="workspace-flow-page" :class="{ 'flow-canvas-mode': viewMode === 'canvas' }">
      <NotebookHeader
        class="notebook-header"
        :flow-name="flowName"
        :lane-name="lane.name"
        :health="health"
        :view-mode="viewMode"
        :kernel-state="kernelState"
        :agents="agents"
        :reactivity="reactivity"
      />
      <div class="body">
        <NotebookCanvasView
          v-if="viewMode === 'canvas'"
          class="canvas"
          :cells="cells"
          :assets="assets"
          :selected-cell-id="selectedCellId"
          :live-states="liveStates"
          :show-all-connections="showAllConnections"
          :card-sizes="cardSizes"
          :zoom="zoom"
          :center-on="centerOn"
          :left-inset="300"
        />
        <div class="grid">
          <NotebooksSidebar
            class="sidebar"
            :lane="lane"
            :health="health"
            :steps="steps"
            :lanes="lanes"
            :cells="assets"
            :activities="activities"
            :opened="true"
          />
          <div class="main">
            <NotebookToolbar
              class="toolbar"
              :view-mode="viewMode"
              :selected-cell-id="selectedCellId"
              :rerunning="rerunning"
            />
            <NotebookBaseView
              v-if="viewMode === 'notebook'"
              :cells="cells"
              :assets="assets"
              :notes="notes"
              :selected-cell-id="selectedCellId"
              :live-states="liveStates"
              height="calc(100vh - 185px)"
            />
          </div>
        </div>
      </div>
      <ExpandedCell v-if="expandedCell" :cell="expandedCell" />
    </div>
  </MainTemplate>
</template>

<script setup lang="ts">
import type { CellLiveState, NotebookAsset, NotebookCellData } from '@/blocks/NotebookCell/cell'
import NotebookHeader from '@/blocks/NotebookHeader/NotebookHeader.vue'
import type { KernelState, NotebookHealthState, PairedAgent, Reactivity, ViewMode } from '@/blocks/NotebookHeader/notebooks'
import type { NotebookCurrentLane, NotebookLaneNode, NotebookLaneStep } from '@/blocks/NotebookMainInfo/lanes'
import type { NotebookActivity } from '@/blocks/NotebooksSidebar/activities'
import NotebooksSidebar from '@/blocks/NotebooksSidebar/NotebooksSidebar.vue'
import MainTemplate from '@/pages/lumlflow/HomePage/MainTemplate.vue'
import ExpandedCell from '../ExpandedCell/ExpandedCell.vue'
import NotebookBaseView from '../NotebookBaseView/NotebookBaseView.vue'
import NotebookCanvasView from '../NotebookCanvasView/NotebookCanvasView.vue'
import type { CardSize } from '../NotebookCanvasView/canvas.helpers'
import NotebookToolbar from '../NotebookToolbar/NotebookToolbar.vue'

type Props = {
  flowName: string
  lane: NotebookCurrentLane
  health?: NotebookHealthState | null
  steps?: NotebookLaneStep[]
  lanes?: NotebookLaneNode[]
  /** The store's `notebookCells`: one asset per cell, in notebook order. */
  assets?: NotebookAsset[]
  cells?: NotebookCellData[]
  /** Markdown of the note cells by slug; the app reads `cell.note`. */
  notes?: Record<string, string>
  activities?: NotebookActivity[]
  liveStates?: Record<string, CellLiveState>
  selectedCellId?: string | null
  viewMode?: ViewMode
  kernelState?: KernelState | null
  reactivity?: Reactivity
  agents?: PairedAgent[]
  rerunning?: boolean
  /** Canvas: the Show / Hide all connections toggle. */
  showAllConnections?: boolean
  /** Canvas: sizes cards were dragged to, by slug. */
  cardSizes?: Record<string, CardSize>
  zoom?: number
  centerOn?: string | null
  /** The cell shown in the expanded (right, half-screen) dialog. */
  expandedCell?: NotebookCellData | null
}

withDefaults(defineProps<Props>(), {
  health: null,
  steps: () => [],
  lanes: () => [],
  assets: () => [],
  cells: () => [],
  notes: () => ({}),
  activities: () => [],
  liveStates: () => ({}),
  selectedCellId: null,
  viewMode: 'notebook',
  kernelState: 'running',
  reactivity: 'auto',
  agents: () => [],
  rerunning: false,
  showAllConnections: false,
  cardSizes: () => ({}),
  zoom: 0.5,
  centerOn: null,
  expandedCell: null,
})
</script>

<style scoped>
/* The panels sit flush: the flow header under the app header, the sidebar against the left
   edge and the flow header, in both views. */
.flow-flush {
  padding: 0;
}
.flow-flush :deep(header.header) {
  margin: 0;
}
.workspace-flow-page {
  flex: 1 1 0%;
  min-height: 0;
  display: flex;
  flex-direction: column;
}
.workspace-flow-page .notebook-header {
  border-radius: 0;
  border-width: 0 0 1px;
}
.body {
  position: relative;
  flex: 1 1 0%;
  min-height: 0;
}
.grid {
  position: relative;
  display: grid;
  grid-template-columns: 292px 1fr;
  height: 100%;
}
.sidebar {
  max-height: calc(100vh - 116px);
  overflow-y: auto;
  scrollbar-width: thin;
}
/* One panel: only the bottom of the whole sidebar is rounded, not each block in it. */
.sidebar > :deep(*) {
  margin: 0;
  border-radius: 0;
  border-left-width: 0;
  border-top-width: 0;
}
.sidebar > :deep(:last-child) {
  border-bottom-right-radius: 8px;
}
.main {
  min-width: 0;
  padding: 8px 16px 0 8px;
}
.toolbar {
  margin-bottom: 8px;
}
/* Canvas: the canvas fills the page and the panels float over it. Empty space between the
   panels lets the pointer through to the canvas. */
.canvas {
  position: absolute;
  inset: 0;
}
.flow-canvas-mode .grid {
  pointer-events: none;
}
.flow-canvas-mode .sidebar,
.flow-canvas-mode .toolbar {
  pointer-events: auto;
}
.flow-canvas-mode .sidebar {
  align-self: start;
}
</style>
