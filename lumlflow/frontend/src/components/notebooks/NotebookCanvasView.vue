<template>
  <div class="wrapper" :class="{ 'full-screen': isFullScreen }">
    <VueFlow
      :nodes="nodes"
      :edges="edges"
      :default-viewport="{ zoom: 1 }"
      :min-zoom="0.2"
      :max-zoom="4"
      :pan-on-drag="true"
      :selection-key-code="null"
      :delete-key-code="null"
      class="w-full h-full"
      @nodes-change="onNodesChange"
      @node-click="flowStore.selectCell($event.node.id)"
      @node-drag-stop="onNodeDragStop"
      @pane-click="flowStore.selectCell(null)"
    >
      <template #node-cell="{ data }">
        <Handle type="target" :position="Position.Left" :connectable="false" class="cell-handle" />
        <Handle type="source" :position="Position.Right" :connectable="false" class="cell-handle" />
        <NotebookCellNode
          :asset="data.asset"
          :cell="data.cell"
          :is-selected="data.cell.slug === flowStore.selectedCellId"
        />
      </template>
      <Background pattern-color="var(--p-content-border-color)" />
    </VueFlow>
    <NotebooksCanvasToolbar
      v-model:zoom="zoomValue"
      v-model:show-all-connections="showAllConnections"
      :can-reset-layout="flowStore.hasCanvasLayout"
      @zoom-in="zoomIn()"
      @zoom-out="zoomOut()"
      @zoom-change="zoomTo($event)"
      @reset-layout="flowStore.resetCanvasLayout()"
      @full-screen="isFullScreen = !isFullScreen"
    />
  </div>
  <div v-if="isFullScreen" class="overlay" @click="isFullScreen = false"></div>
</template>

<script setup lang="ts">
import '@vue-flow/core/dist/style.css'
import '@vue-flow/core/dist/theme-default.css'
import { computed, onUnmounted, ref, watch } from 'vue'
import { onKeyStroke } from '@vueuse/core'
import { Background } from '@vue-flow/background'
import {
  Handle,
  Position,
  useVueFlow,
  VueFlow,
  type Node,
  type NodeChange,
  type NodeDragEvent,
} from '@vue-flow/core'
import type { CellNodeData } from '@/components/notebooks/notebooks.interface'
import { useFlowStore } from '@/store/flow'
import { buildCanvasEdges } from '@/components/notebooks/canvas.helpers'
import NotebookCellNode from '@/components/notebooks/cell/NotebookCellNode.vue'
import NotebooksCanvasToolbar from '@/components/notebooks/NotebooksCanvasToolbar.vue'

const flowStore = useFlowStore()
const showAllConnections = ref(false)
const nodes = computed(() => {
  const assets = new Map(flowStore.notebookCells.map((asset) => [asset.id, asset]))
  const result: Node<CellNodeData>[] = []
  for (const cell of flowStore.cells) {
    const asset = assets.get(cell.slug)
    const position = flowStore.canvasLayout.get(cell.slug)
    if (!asset || !position) continue
    result.push({
      id: cell.slug,
      type: 'cell',
      position,
      sourcePosition: Position.Right,
      targetPosition: Position.Left,
      data: { asset, cell },
    })
  }
  return result
})
const edges = computed(() =>
  buildCanvasEdges(flowStore.canvasEdges, flowStore.selectedCellId, showAllConnections.value),
)

const { zoomIn, zoomOut, zoomTo, viewport, setCenter, findNode } = useVueFlow()

function onNodesChange(changes: NodeChange[]) {
  for (const change of changes) {
    if (change.type === 'select') {
      if (change.selected) flowStore.selectCell(change.id)
      else if (flowStore.selectedCellId === change.id) flowStore.selectCell(null)
    }
    if (change.type === 'dimensions' && change.dimensions) {
      const previous = flowStore.measuredCards.get(change.id)
      const { width, height } = change.dimensions
      if (previous?.width !== width || previous.height !== height) {
        flowStore.measuredCards.set(change.id, { width, height })
      }
    }
  }
}

onUnmounted(() => flowStore.measuredCards.clear())

function onNodeDragStop({ nodes }: NodeDragEvent) {
  flowStore.saveCanvasPositions(
    Object.fromEntries(nodes.map((node) => [node.id, { ...node.position }])),
  )
}

const zoomValue = ref((viewport.value.zoom * 100).toFixed())
const isFullScreen = ref(false)
onKeyStroke('Escape', () => {
  isFullScreen.value = false
})

watch(
  () => viewport.value.zoom,
  (value) => {
    zoomValue.value = (value * 100).toFixed()
  },
)

// Wait for measurements when arriving from the notebook. Reflow and resizing
// must not keep pulling the viewport back to the selection.
let initial = true
watch(
  () => {
    const id = flowStore.selectedCellId ?? (initial ? nodes.value[0]?.id : undefined)
    const node = id && findNode(id)
    return node && node.dimensions.width && node.dimensions.height ? node : null
  },
  (node) => {
    if (!node) return
    initial = false
    const position = flowStore.canvasLayout.get(node.id)
    if (!position) return
    const zoom = viewport.value.zoom
    const inset = isFullScreen.value ? 0 : flowStore.isSidebarOpened ? 300 : 62
    setCenter(
      position.x + node.dimensions.width / 2 - inset / (2 * zoom),
      position.y + node.dimensions.height / 2,
      { zoom, duration: 300 },
    )
  },
  { immediate: true, flush: 'post' },
)
</script>

<style scoped>
@reference "@/assets/css/index.css";

.wrapper {
  @apply absolute inset-0 isolate bg-(--p-content-background);
}

.overlay {
  @apply fixed inset-0 z-[999] bg-black/30;
}

.wrapper.full-screen {
  @apply fixed inset-4 z-1000 rounded-lg overflow-hidden;
}

.cell-handle {
  opacity: 0;
  pointer-events: none;
}
</style>

<style>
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
