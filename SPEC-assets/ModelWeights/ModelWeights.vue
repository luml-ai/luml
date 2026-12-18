<template>
  <div class="weights">
    <DataTable :value="layers" size="small">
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
import { computed } from 'vue'
import { ChevronDown, ChevronRight } from 'lucide-vue-next'
import { Column, DataTable } from '@/ui'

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
}

const props = withDefaults(defineProps<Props>(), { openLayer: undefined })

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
