<template>
  <div class="wrapper" :style="{ height }">
    <VueFlow
      :nodes="canvas.nodes"
      :edges="canvas.edges"
      :default-viewport="{ zoom }"
      :min-zoom="0.2"
      :max-zoom="4"
      class="flow"
      @nodes-initialized="centerView"
    >
      <template #node-cell="{ data }">
        <Handle type="target" :position="Position.Left" :connectable="false" class="cell-handle" />
        <Handle type="source" :position="Position.Right" :connectable="false" class="cell-handle" />
        <NotebookCellNode
          :asset="data.asset"
          :cell="data.cell"
          :is-selected="data.cell.slug === selectedCellId"
          :live="liveStates[data.cell.slug] ?? null"
          :size="cardSizes[data.cell.slug] ?? null"
        />
      </template>
      <Background pattern-color="var(--p-content-border-color)" />
    </VueFlow>
    <NotebooksCanvasToolbar
      :zoom="(zoom * 100).toFixed()"
      :show-all-connections="showAllConnections"
      :can-reset-layout="Object.keys(cardSizes).length > 0"
    />
  </div>
</template>

<script setup lang="ts">
import '@vue-flow/core/dist/style.css'
import '@vue-flow/core/dist/theme-default.css'
import { computed } from 'vue'
import { Background } from '@vue-flow/background'
import { Handle, Position, VueFlow, useVueFlow } from '@vue-flow/core'
import type { CellLiveState, NotebookAsset, NotebookCellData } from '@/blocks/NotebookCell/cell'
import NotebookCellNode from '../NotebookCellNode/NotebookCellNode.vue'
import NotebooksCanvasToolbar from './NotebooksCanvasToolbar.vue'
import { buildCanvas, type CardSize } from './canvas.helpers'

// Props mirror what the app reads from the flow store: `cells`, `notebookCells` (here
// `assets`), `selectedCellId` and `cellLiveStates`.
type Props = {
  cells: NotebookCellData[]
  assets: NotebookAsset[]
  selectedCellId?: string | null
  liveStates?: Record<string, CellLiveState>
  /** The Show / Hide all connections toggle in the view controls (local state in the app). */
  showAllConnections?: boolean
  /** Sizes cards were dragged to, by slug (`cellNodeSizes` in the app). */
  cardSizes?: Record<string, CardSize>
  zoom?: number
  /** The cell the view centres on; the selected cell, else the first one. */
  centerOn?: string | null
  height?: string
  /** Screen width covered by floating panels on the left; the view centres in the rest. */
  leftInset?: number
}

const props = withDefaults(defineProps<Props>(), {
  selectedCellId: null,
  liveStates: () => ({}),
  showAllConnections: false,
  cardSizes: () => ({}),
  zoom: 1,
  centerOn: null,
  height: '100%',
  leftInset: 0,
})

const canvas = computed(() =>
  buildCanvas(props.cells, props.assets, props.selectedCellId, props.showAllConnections, props.cardSizes),
)

const { findNode, setCenter } = useVueFlow()

// The app centres the selected cell (a watcher on `selectedCellId`); the design centres the
// cell a story names, so the chain around it is in view.
function centerView(): void {
  const target = findNode(props.centerOn ?? props.selectedCellId ?? canvas.value.nodes[0]?.id ?? '')
  if (!target) return
  setCenter(target.computedPosition.x + target.dimensions.width / 2 - props.leftInset / 2 / props.zoom, target.computedPosition.y + target.dimensions.height / 2, {
    zoom: props.zoom,
  })
}
</script>

<style scoped>
.wrapper {
  position: relative;
  background-color: var(--p-content-background);
}
.flow {
  width: 100%;
  height: 100%;
}
</style>

<style>
/* Edges attach to the left and right sides of a card; the anchor points stay invisible. */
.vue-flow__handle.cell-handle {
  opacity: 0;
  pointer-events: none;
}
/* Vue Flow renders edges outside this component's scope. */
.vue-flow__edge .vue-flow__edge-path {
  transition:
    stroke 0.2s ease,
    stroke-width 0.2s ease;
}
.vue-flow__edge.edge--lit .vue-flow__edge-path {
  stroke: var(--p-primary-color);
  stroke-width: 2;
}
</style>
