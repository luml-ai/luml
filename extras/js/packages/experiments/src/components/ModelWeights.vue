<template>
  <section v-if="summary.layers.length || initialView === 'Graph'" class="weights">
    <h3>Weights</h3>
    <div class="head">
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
        :graph="graph"
        :layers="summary.layers"
        @select="paths = $event"
      />
    </div>
    <div v-if="view === 'Graph' && !graph" class="empty-message">
      <span>No graph for this model</span>
      <span>It could not be read from the model's code when the model was saved.</span>
    </div>
    <template v-if="layers.length">
      <DataTable :value="layers" size="small" data-key="name" @row-click="toggle($event.data)">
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
      </DataTable>
      <div v-if="open" class="layer">
        <h4>{{ open.name }}</h4>
        <div class="plot">
          <svg
            :viewBox="`0 0 ${open.counts.length} 1`"
            preserveAspectRatio="none"
            role="img"
            :aria-label="`Distribution of ${open.name}`"
          >
            <path :d="bars(open.counts)" />
          </svg>
          <span
            v-for="(tick, i) in ticks"
            :key="i"
            :style="{ left: ticks.length === 1 ? '50%' : i * 50 + '%' }"
            >{{ statistic(tick) }}</span
          >
        </div>
      </div>
    </template>
  </section>
</template>

<script setup lang="ts">
import { computed, ref, shallowRef, watch } from 'vue'
import { ChevronDown, ChevronRight } from '@lucide/vue'
import { Column, DataTable, SelectButton } from 'primevue'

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
  }>(),
  { initialView: 'Layers' },
)
const view = ref<string>(props.initialView)
const open = shallowRef<WeightLayer>()
const paths = ref<string[]>([])
const layers = computed(() => {
  if (view.value === 'Layers') return props.summary.layers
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
