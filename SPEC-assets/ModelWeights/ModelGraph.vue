<template>
  <div class="graph">
    <VueFlow
      :nodes="flowNodes"
      :edges="flowEdges"
      :nodes-draggable="false"
      :nodes-connectable="false"
      :min-zoom="0.2"
      :max-zoom="2"
      class="flow"
      @pane-ready="place"
      @node-click="({ node }) => node.selectable && emit('select', node.id)"
      @edge-mouse-enter="({ edge }) => (shownEdge = edge.id)"
      @edge-mouse-leave="shownEdge = undefined"
    >
      <template #node-layer="{ data }">
        <!-- An opened module: a frame around its children, with the module's name on top. -->
        <div
          v-if="data.kind === 'group'"
          class="group"
          :style="{ width: `${data.size.width}px`, height: `${data.size.height}px` }"
        >
          <span class="group-name">
            <ChevronDown :size="14" />
            {{ data.module }}
          </span>
        </div>
        <div v-else class="node" :class="[`node--${data.kind}`, { 'node--selected': data.selected }]">
          <Handle type="target" :position="Position.Top" />
          <span class="node-type">{{ data.type }}</span>
          <span v-if="data.module" class="node-module">
            {{ data.module }}<template v-if="data.count"> × {{ data.count }}</template>
          </span>
          <!-- A folded module or a stack of repeated modules opens in place. -->
          <ChevronRight v-if="FOLDED.includes(data.kind)" :size="14" class="node-open" />
          <Handle type="source" :position="Position.Bottom" />
        </div>
      </template>
      <Background pattern-color="var(--p-content-border-color)" />
    </VueFlow>
  </div>
</template>

<script setup lang="ts">
// Read-only Vue Flow canvas, as `Blocks/RunGraph`. The app lays out the nodes that show, top
// to bottom (dagre in the LUML app), and folds and opens modules; here each state is a
// sample with fixed positions in `sample.ts`.
import '@vue-flow/core/dist/style.css'
import '@vue-flow/core/dist/theme-default.css'
import { computed, ref } from 'vue'
import { ChevronDown, ChevronRight } from 'lucide-vue-next'
import { Background } from '@vue-flow/background'
import { Handle, MarkerType, Position, VueFlow, type VueFlowStore } from '@vue-flow/core'

export type ModelGraphNode = {
  id: string
  /** The class of the layer or module ("Linear"), the operation ("add") or the name of an input or output. */
  type: string
  /**
   * `layer`: a layer with weights; `module`: a folded module; `stack`: folded modules that
   * differ only by a number; `group`: the frame of an opened module; `op`: an operation
   * between layers; `io`: an input or output.
   */
  kind: 'layer' | 'module' | 'stack' | 'group' | 'op' | 'io'
  /** Layers, modules, stacks and groups: the module name, the prefix of its rows in the table. */
  module?: string
  /** Operations: the module the operation runs inside. */
  scope?: string
  /** Stacks: how many modules the stack holds. */
  count?: number
  /** Groups: the size of the frame. */
  size?: { width: number; height: number }
  position: { x: number; y: number }
}

export type ModelGraphEdge = {
  from: string
  to: string
  /** Shape of the tensor that passes along the edge, when it is known: the edge's tooltip. */
  shape?: number[]
}

export type ModelGraphData = {
  /** The nodes that show now. */
  nodes: ModelGraphNode[]
  edges: ModelGraphEdge[]
  /** Nodes of the whole graph with every module opened. */
  nodesTotal: number
}

const FOLDED = ['module', 'stack']
const NODE_WIDTH = 200

const props = defineProps<{
  graph: ModelGraphData
  selectedNode?: string
  /** Id of the node a search found: the canvas opens centered on it. */
  centerOn?: string
  /** Id (`<from>-<to>`) of the edge the pointer is on: its tooltip shows. */
  hoveredEdge?: string
}>()
const emit = defineEmits<{ select: [id: string] }>()

const flowNodes = computed(() =>
  props.graph.nodes.map((node) => ({
    id: node.id,
    type: 'layer',
    position: node.position,
    // A frame sits under its children.
    zIndex: node.kind === 'group' ? -1 : 0,
    // Layers and folded modules have rows to show.
    selectable: ['layer', 'module', 'stack'].includes(node.kind),
    data: { ...node, selected: node.id === props.selectedNode },
  })),
)

// The pointer on an edge shows its tooltip, as in the app; a story sets the start.
const shownEdge = ref(props.hoveredEdge)

const flowEdges = computed(() =>
  props.graph.edges.map(({ from, to, shape }) => {
    const id = `${from}-${to}`
    return {
      id,
      source: from,
      target: to,
      markerEnd: MarkerType.ArrowClosed,
      // The tooltip of an edge: the shape of the tensor that passes along it.
      ...(shape && id === shownEdge.value
        ? {
            label: shape.join(' × '),
            labelShowBg: true,
            labelBgPadding: [8, 5] as [number, number],
            labelBgBorderRadius: 6,
            labelBgStyle: { fill: 'var(--p-tooltip-background)' },
            labelStyle: { fill: 'var(--p-tooltip-color)', fontSize: '12px' },
          }
        : {}),
    }
  }),
)

// The whole graph at its real size or smaller; after a search, the found node in the middle.
function place(flow: VueFlowStore) {
  const found = props.graph.nodes.find((node) => node.id === props.centerOn)
  if (found) flow.setCenter(found.position.x + NODE_WIDTH / 2, found.position.y + 120, { zoom: 1 })
  else flow.fitView({ maxZoom: 1 })
}
</script>

<style scoped>
.graph {
  height: 520px;
  border-radius: 8px;
  border: 1px solid var(--p-content-border-color);
  overflow: hidden;
}
.node {
  position: relative;
  width: 200px;
  display: flex;
  flex-direction: column;
  align-items: center;
  gap: 2px;
  font-size: 13px;
  line-height: 1.3;
}
.node--layer,
.node--module,
.node--stack {
  padding: 8px 12px;
  border-radius: 8px;
  border: 1px solid var(--p-content-border-color);
  background-color: var(--p-card-background);
  box-shadow: var(--card-shadow);
  cursor: pointer;
  transition: border-color 0.3s;
}
/* Room for the chevron that opens a folded module or a stack. */
.node--module,
.node--stack {
  padding-inline: 12px 28px;
}
/* A stack looks like several cards, one behind the other. */
.node--stack {
  box-shadow:
    4px 4px 0 -1px var(--p-card-background),
    4px 4px 0 0 var(--p-content-border-color),
    8px 8px 0 -1px var(--p-card-background),
    8px 8px 0 0 var(--p-content-border-color);
}
.node--layer:hover,
.node--module:hover,
.node--stack:hover,
.node--selected {
  border-color: var(--p-primary-color);
}
.node-type {
  font-weight: 500;
}
.node-module {
  max-width: 100%;
  overflow: hidden;
  text-overflow: ellipsis;
  white-space: nowrap;
  font-family: monospace;
  font-size: 12px;
  color: var(--p-text-muted-color);
}
.node-open {
  position: absolute;
  top: 50%;
  right: 10px;
  transform: translateY(-50%);
  color: var(--p-text-muted-color);
}
/* Operations and the model's inputs and outputs are plain pills: nothing opens from them. */
.node--op .node-type,
.node--io .node-type {
  padding: 2px 10px;
  border-radius: 999px;
  border: 1px solid var(--p-content-border-color);
  background-color: var(--p-content-background);
  font-weight: 400;
  color: var(--p-text-muted-color);
}
.node--io .node-type {
  font-family: monospace;
  font-size: 12px;
}
.group {
  border-radius: 8px;
  border: 1px solid var(--p-content-border-color);
  /* Opaque, so that frames inside frames keep one tone at any depth: the borders show the nesting. */
  background-color: color-mix(in srgb, var(--p-text-color) 3%, var(--p-card-background));
}
.group-name {
  display: inline-flex;
  align-items: center;
  gap: 6px;
  padding: 8px 12px;
  font-family: monospace;
  font-size: 12px;
  line-height: 1.3;
  color: var(--p-text-muted-color);
  cursor: pointer;
}
/* The graph is read-only: no connection handles. */
.flow :deep(.vue-flow__handle) {
  opacity: 0;
  pointer-events: none;
}
</style>
