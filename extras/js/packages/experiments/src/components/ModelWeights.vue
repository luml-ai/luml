<template>
  <section
    v-if="summary.layers.length || initialView === 'Graph'"
    class="weights"
    :class="{ folded: hidden }"
  >
    <h3>
      <button
        v-if="collapsible"
        type="button"
        class="fold"
        :aria-expanded="!folded"
        @click="folded = !folded"
      >
        <component :is="folded ? ChevronRight : ChevronDown" :size="14" />
        Weights
        <span v-if="folded" class="count"
          >{{ summary.layers.length }} {{ summary.layers.length === 1 ? 'layer' : 'layers' }}</span
        >
      </button>
      <template v-else>Weights</template>
    </h3>
    <div v-if="!hidden" class="head">
      <SelectButton
        v-if="summary.layers.length"
        v-model="view"
        :options="['Layers', 'Graph']"
        :allow-empty="false"
        size="small"
        aria-label="View"
      />
      <ModelGraph
        v-if="view === 'Graph' && graph"
        v-model:query="query"
        :graph="graph"
        :layers="summary.layers"
        @select="paths = $event"
      />
      <div v-else-if="view === 'Layers'" class="search">
        <IconField>
          <InputIcon><Search :size="12" /></InputIcon>
          <InputText
            v-model="query"
            v-tooltip.top="searchHint"
            :placeholder="graph ? 'Search by name or type' : 'Search by name'"
            aria-label="Search layers"
            size="small"
          />
        </IconField>
        <span v-if="query.trim()" class="found">
          {{ layers.length ? `${layers.length} of ${summary.layers.length}` : 'No layers match' }}
        </span>
      </div>
    </div>
    <div v-if="!hidden && view === 'Graph' && !graph" class="empty-message">
      <span>No graph for this model</span>
      <span>It could not be read from the model's code when the model was saved.</span>
    </div>
    <template v-if="!hidden && layers.length">
      <DataTable
        :value="layers"
        :expanded-rows="open ? { [open.name]: true } : {}"
        size="small"
        data-key="name"
        @row-click="toggle($event.data)"
      >
        <Column field="name" header="Layer" sortable>
          <template #body="{ data }">
            <button type="button" :aria-expanded="open === data" @click.stop="toggle(data)">
              <component :is="open === data ? ChevronDown : ChevronRight" :size="14" />
              {{ data.name }}
            </button>
          </template>
        </Column>
        <Column field="shape" header="Shape">
          <template #body="{ data }">{{ data.shape.join(' × ') || '[]' }}</template>
        </Column>
        <Column field="parameters" header="Parameters" sortable>
          <template #body="{ data }">{{ compact.format(data.parameters) }}</template>
        </Column>
        <Column field="mean" header="Mean" sortable>
          <template #body="{ data }">{{ statistic(data.mean) }}</template>
        </Column>
        <Column field="std" header="Std" sortable>
          <template #body="{ data }">{{ statistic(data.std) }}</template>
        </Column>
        <Column header="Distribution">
          <template #body="{ data }">
            <svg
              class="spark"
              :viewBox="`0 0 ${data.counts.length} 1`"
              preserveAspectRatio="none"
              aria-hidden="true"
            >
              <path :d="bars(data.counts)" />
            </svg>
          </template>
        </Column>
        <template #expansion>
          <template v-if="open">
            <div class="layer">
              <h4>{{ open.name }}</h4>
              <div class="plot">
                <svg
                  :viewBox="`0 0 ${open.counts.length} 1`"
                  preserveAspectRatio="none"
                  role="img"
                  :aria-label="`Distribution of ${open.name}`"
                  @mousemove="point"
                  @mouseleave="hover = undefined"
                >
                  <rect v-if="hover !== undefined" class="band" :x="hover" width="1" height="1" />
                  <path :d="bars(open.counts)" />
                </svg>
                <div v-if="tip" class="tip" role="tooltip" :style="{ left: tip.left }">
                  <b>{{ tip.range }}</b>
                  {{ tip.count }}
                </div>
                <span
                  v-for="(tick, i) in ticks"
                  :key="i"
                  :style="{ left: ticks.length === 1 ? '50%' : i * 50 + '%' }"
                  >{{ statistic(tick) }}</span
                >
              </div>
            </div>
          </template>
        </template>
      </DataTable>
    </template>
  </section>
</template>

<script setup lang="ts">
import { computed, ref, shallowRef, watch } from 'vue'
import { useLocalStorage } from '@vueuse/core'
import { ChevronDown, ChevronRight, Search } from '@lucide/vue'
import { Column, DataTable, IconField, InputIcon, InputText, SelectButton } from 'primevue'

import ModelGraph from './ModelGraph.vue'
import type { ModelGraphData } from '../lib/modelGraph'

export interface WeightLayer {
  name: string
  shape: number[]
  parameters: number
  mean: number | null
  std: number | null
  min: number | null
  max: number | null
  counts: number[]
}

export interface WeightsSummary {
  layers: WeightLayer[]
}

const props = withDefaults(
  defineProps<{
    summary: WeightsSummary
    graph?: ModelGraphData
    initialView?: 'Layers' | 'Graph'
    /** The block can be folded to its title. The choice is kept in the browser. */
    collapsible?: boolean
  }>(),
  { initialView: 'Layers', collapsible: true },
)
const folded = useLocalStorage('luml.experiments.weights.folded', false)
const hidden = computed(() => props.collapsible && folded.value)
const query = ref('')
const searchHint = computed(() =>
  props.graph
    ? 'Finds layers by name and by the type of their module, such as Linear.'
    : 'Finds layers by name.',
)
const view = ref<string>(props.initialView)
const open = shallowRef<WeightLayer>()
const paths = ref<string[]>([])
// The type of the module that owns each parameter, when the graph knows it.
const types = computed(() => {
  const types = new Map(Object.entries(props.graph?.modules ?? {}))
  for (const node of props.graph?.nodes ?? [])
    if (node.module !== undefined) types.set(node.module, node.type)
  return types
})
function ownerType(name: string) {
  for (let path = name; path; ) {
    path = path.slice(0, Math.max(0, path.lastIndexOf('.')))
    const type = types.value.get(path)
    if (type !== undefined) return type
  }
  return ''
}
const layers = computed(() => {
  if (view.value === 'Layers') {
    const term = query.value.trim().toLowerCase()
    if (!term) return props.summary.layers
    return props.summary.layers.filter(
      ({ name }) =>
        name.toLowerCase().includes(term) || ownerType(name).toLowerCase().includes(term),
    )
  }
  return props.summary.layers.filter((layer) =>
    paths.value.some((path) =>
      path ? layer.name.startsWith(path + '.') : !layer.name.includes('.'),
    ),
  )
})
watch(view, () => {
  paths.value = []
})
watch(layers, () => {
  open.value = undefined
})
// The bar under the pointer in the open layer's histogram.
const hover = ref<number>()
watch(open, () => {
  hover.value = undefined
})
function point(event: MouseEvent) {
  const { left, width } = (event.currentTarget as Element).getBoundingClientRect()
  const bins = open.value!.counts.length
  const index = Math.floor(((event.clientX - left) / width) * bins)
  hover.value = width && index >= 0 && index < bins ? index : undefined
}
const tip = computed(() => {
  const layer = open.value
  if (!layer || hover.value === undefined) return undefined
  const { counts, min, max } = layer
  const count = counts[hover.value]!
  const total = counts.reduce((sum, n) => sum + n, 0)
  const values = `${count.toLocaleString('en-US')} ${count === 1 ? 'value' : 'values'}`
  const share = total ? ` · ${Number(((count / total) * 100).toPrecision(2))}%` : ''
  let range = 'No range'
  if (min !== null && max !== null) {
    const edge = (i: number) => statistic(min + ((max - min) * i) / counts.length)
    range =
      min === max ? String(statistic(min)) : `${edge(hover.value)} to ${edge(hover.value + 1)}`
  }
  return {
    range,
    count: values + share,
    left: `${((hover.value + 0.5) / counts.length) * 100}%`,
  }
})
const compact = new Intl.NumberFormat('en', { notation: 'compact', maximumFractionDigits: 1 })
function statistic(value: number | null) {
  return value == null ? '—' : Number(value.toPrecision(3))
}
function toggle(layer: WeightLayer) {
  open.value = open.value === layer ? undefined : layer
}
function bars(counts: number[]) {
  const peak = counts.reduce((max, count) => Math.max(max, count), 1)
  return counts.map((count, i) => `M${i + 0.1} 1v-${count / peak}h0.8V1Z`).join('')
}
const ticks = computed(() => {
  const { min, max } = open.value!
  if (min === null || max === null || min === max) return [min]
  return [min, min / 2 + max / 2, max]
})
</script>

<style scoped>
.weights {
  display: flex;
  flex-direction: column;
  align-items: flex-start;
  gap: 24px;
  padding: 12px;
  border: 1px solid var(--p-content-border-color);
  border-radius: 8px;
  font-size: 14px;
}
.head {
  display: flex;
  flex-wrap: wrap;
  width: 100%;
  align-items: center;
  gap: 24px 12px;
}
h3,
h4 {
  font-size: 14px;
  font-weight: 500;
  margin: 0 0 -12px;
}
.weights :deep(.p-datatable),
.layer {
  width: 100%;
  min-width: 0;
}
.weights :deep(tbody tr) {
  cursor: pointer;
}
.weights :deep(tbody tr.p-datatable-row-expansion) {
  cursor: default;
}
button {
  background: none;
  border: 0;
  padding: 0;
  font: inherit;
  color: inherit;
  display: flex;
  align-items: center;
  gap: 6px;
  cursor: pointer;
}
/* The title's negative margin pulls the next row closer. Folded, there is no next row. */
.folded h3 {
  margin: 0;
}
.fold,
.fold[aria-expanded='true'] {
  font-weight: 500;
  color: inherit;
}
.count,
.found {
  font-size: 12px;
  font-weight: 400;
  color: var(--p-text-muted-color);
}
.search {
  display: flex;
  align-items: center;
  gap: 12px;
  margin-left: auto;
}
button[aria-expanded='true'] {
  font-weight: 600;
  color: var(--p-primary-color);
}
.plot svg,
.spark {
  fill: var(--p-primary-color);
  width: 100%;
  height: 100%;
  display: block;
}
.spark {
  width: 120px;
  height: 24px;
}
h4 {
  font-size: 16px;
  margin-bottom: 12px;
}
.plot {
  position: relative;
  height: 160px;
  margin: 0 12px 20px;
  border-bottom: 2px solid var(--p-content-border-color);
  font-size: 12px;
  color: var(--p-text-muted-color);
}
.band {
  fill: var(--p-content-hover-background);
}
.tip {
  position: absolute;
  bottom: calc(100% + 4px);
  transform: translateX(-50%);
  display: flex;
  flex-direction: column;
  gap: 2px;
  padding: 6px 10px;
  border-radius: 6px;
  background: var(--p-tooltip-background);
  color: var(--p-tooltip-color);
  white-space: nowrap;
  pointer-events: none;
  z-index: 1;
}
.plot span {
  position: absolute;
  top: calc(100% + 6px);
  transform: translateX(-50%);
  line-height: 1;
}
.empty-message {
  align-self: stretch;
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
.empty-message span + span {
  font-size: 14px;
}
</style>
