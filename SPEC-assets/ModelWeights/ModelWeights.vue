<template>
  <div class="weights">
    <!-- product:PROP-005: the layers as a table or as the graph of the model. -->
    <div class="head">
      <SelectButton v-model="shownView" :options="VIEWS" :allow-empty="false" size="small" aria-label="View" />
      <!-- A graph opens folded; search opens the path to a layer, "Expand all" opens every module. -->
      <div v-if="shownView === 'Graph' && graph" class="graph-tools">
        <IconField>
          <InputIcon>
            <Search :size="12" />
          </InputIcon>
          <InputText :model-value="query" placeholder="Search layers" size="small" />
        </IconField>
        <!-- Several layers match: the canvas is on one of them, the arrows go to the others. -->
        <template v-if="matches && matches.total > 1">
          <span class="matches">{{ matches.at }} of {{ matches.total }}</span>
          <Button severity="secondary" variant="text" size="small" aria-label="Previous match">
            <template #icon>
              <ChevronUp :size="14" />
            </template>
          </Button>
          <Button severity="secondary" variant="text" size="small" aria-label="Next match">
            <template #icon>
              <ChevronDown :size="14" />
            </template>
          </Button>
        </template>
        <span v-else-if="matches && matches.total === 0" class="matches">No layers match</span>
        <span v-tooltip.top="tooManyNodes ? 'Too many layers to show at once' : undefined">
          <Button label="Expand all" severity="secondary" variant="text" size="small" :disabled="tooManyNodes" />
        </span>
      </div>
    </div>

    <template v-if="shownView === 'Graph'">
      <ModelGraph
        v-if="graph"
        :graph="graph"
        :selected-node="shownNode"
        :center-on="query ? shownNode : undefined"
        :hovered-edge="hoveredEdge"
        @select="shownNode = $event"
      />
      <!-- The graph could not be captured when the model was saved; the table still works. -->
      <div v-else class="empty-message">
        <span>No graph for this model</span>
        <span class="empty-hint">It could not be read from the model's code when the model was saved.</span>
      </div>
    </template>

    <DataTable v-if="shownLayers.length" :value="shownLayers" size="small">
      <Column field="name" header="Layer" sortable>
        <template #body="{ data }">
          <span class="layer-name" :class="{ 'layer-name--open': data.name === openLayer }">
            <component :is="data.name === openLayer ? ChevronDown : ChevronRight" :size="14" />
            {{ data.name }}
          </span>
        </template>
      </Column>
      <Column field="shape" header="Shape"></Column>
      <Column field="parameters" header="Parameters" sortable></Column>
      <Column field="mean" header="Mean" sortable></Column>
      <Column field="std" header="Std" sortable></Column>
      <Column header="Distribution">
        <template #body="{ data }">
          <svg class="spark" :viewBox="`0 0 ${data.counts.length} 1`" preserveAspectRatio="none" aria-hidden="true">
            <rect
              v-for="(count, bin) in data.counts"
              :key="bin"
              :x="bin + 0.1"
              :y="1 - count"
              width="0.8"
              :height="count"
              class="bar"
            />
          </svg>
        </template>
      </Column>
    </DataTable>

    <!-- A click on a row opens the layer's histogram. -->
    <div v-if="open" class="layer">
      <h3 class="layer-title">{{ open.name }}</h3>
      <div class="plot">
        <svg class="plot-svg" :viewBox="`0 0 ${open.counts.length} 1`" preserveAspectRatio="none" aria-hidden="true">
          <rect
            v-for="(count, bin) in open.counts"
            :key="bin"
            :x="bin + 0.05"
            :y="1 - count"
            width="0.9"
            :height="count"
            class="bar"
          />
        </svg>
        <span v-for="tick in ticks" :key="tick.label" class="label" :style="{ left: `${tick.at}%` }">{{ tick.label }}</span>
      </div>
    </div>
  </div>
</template>

<script setup lang="ts">
// Static SVG histograms; the app would draw the opened one with Plotly.
import { computed, ref } from 'vue'
import { ChevronDown, ChevronRight, ChevronUp, Search } from 'lucide-vue-next'
import { Button, Column, DataTable, IconField, InputIcon, InputText, SelectButton } from '@/ui'
import ModelGraph, { type ModelGraphData } from './ModelGraph.vue'

export type WeightLayer = {
  name: string
  shape: string
  parameters: string
  mean: number
  std: number
  /** Share of values per bin, 0..1, over `range`. */
  counts: number[]
}

type Props = {
  layers: WeightLayer[]
  range: [number, number]
  /** Name of the layer whose histogram is open. */
  openLayer?: string
  /** The graph of the model; missing when it could not be captured at save time. */
  graph?: ModelGraphData
  /** The view shown first. */
  view?: View
  /** Id of the graph node whose rows are shown under the graph. */
  selectedNode?: string
  /** Text in the graph's search field; the graph is then centered on `selectedNode`. */
  query?: string
  /** What the search found: `at` is the match the canvas is on, counted from 1. */
  matches?: { at: number; total: number }
  /** Id (`<from>-<to>`) of the graph edge the pointer is on. */
  hoveredEdge?: string
}

type View = 'Layers' | 'Graph'
const VIEWS: View[] = ['Layers', 'Graph']

const props = withDefaults(defineProps<Props>(), {
  openLayer: undefined,
  graph: undefined,
  view: 'Layers',
  selectedNode: undefined,
  query: undefined,
  matches: undefined,
  hoveredEdge: undefined,
})

// "Expand all" is off for a graph too large to read with every module opened.
const MAX_NODES_SHOWN = 300
const tooManyNodes = computed(() => (props.graph?.nodesTotal ?? 0) > MAX_NODES_SHOWN)

// The switch and a click on a node work on their own, as in the app; a story sets the start.
const shownView = ref<View>(props.view)
const shownNode = ref(props.selectedNode)

// Under the graph: the rows of the layer that was clicked, or of every layer under a folded
// module or a stack; nothing before a click.
const shownLayers = computed(() => {
  if (shownView.value === 'Layers') return props.layers
  const module = props.graph?.nodes.find((node) => node.id === shownNode.value)?.module
  return module ? props.layers.filter((layer) => layer.name.startsWith(`${module}.`)) : []
})

const open = computed(() => props.layers.find((layer) => layer.name === props.openLayer))

const ticks = computed(() => {
  const [min, max] = props.range
  return [
    { label: String(min), at: 0 },
    { label: String(+((min + max) / 2).toFixed(3)), at: 50 },
    { label: String(max), at: 100 },
  ]
})

</script>

<style scoped>
.weights {
  display: flex;
  flex-direction: column;
  gap: 24px;
  font-size: 14px;
}
.head {
  display: flex;
  justify-content: space-between;
  align-items: center;
  gap: 12px;
}
.graph-tools {
  display: flex;
  align-items: center;
  gap: 4px;
}
.matches {
  padding-inline: 8px;
  font-size: 12px;
  white-space: nowrap;
  color: var(--p-text-muted-color);
}
.empty-message {
  display: flex;
  flex-direction: column;
  gap: 8px;
  align-items: center;
  justify-content: center;
  height: 200px;
  font-size: 16px;
  text-align: center;
  color: var(--p-form-field-float-label-color);
}
.empty-hint {
  font-size: 14px;
}
.spark {
  display: block;
  width: 120px;
  height: 24px;
}
.bar {
  fill: var(--p-primary-color);
}
.layer-name {
  display: flex;
  align-items: center;
  gap: 6px;
  cursor: pointer;
}
.layer-name--open {
  font-weight: 600;
  color: var(--p-primary-color);
}
.layer {
  display: flex;
  flex-direction: column;
  gap: 12px;
}
.layer-title {
  font-size: 16px;
  font-weight: 500;
}
.plot {
  position: relative;
  height: 160px;
  margin-bottom: 20px;
  border-bottom: 2px solid var(--p-content-border-color);
  font-size: 12px;
  color: var(--p-text-muted-color);
}
.plot-svg {
  display: block;
  width: 100%;
  height: 100%;
}
.label {
  position: absolute;
  top: calc(100% + 6px);
  transform: translateX(-50%);
  line-height: 1;
}
</style>
