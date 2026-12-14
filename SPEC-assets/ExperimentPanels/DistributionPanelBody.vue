<template>
  <div class="distribution">
    <div class="runs">
      <div v-for="run in panel.runs" :key="run.modelId" class="run">
        <span v-if="panel.runs.length > 1" class="run-name">
          <span class="run-dot" :style="{ backgroundColor: modelsInfo[run.modelId]?.color }"></span>
          {{ modelsInfo[run.modelId]?.name }}
        </span>
        <!-- Heatmap: steps across, values up, colour = share of values in the bin. -->
        <div class="plot">
          <svg
            class="plot-svg plot-svg--clickable"
            :viewBox="`0 0 ${panel.steps.length} ${bins}`"
            preserveAspectRatio="none"
            aria-hidden="true"
            @click="openAt"
          >
            <!-- With the full range shown, the main mass shrinks to the thin band it really is. -->
            <g :transform="massTransform">
              <template v-for="(column, stepIndex) in run.counts" :key="stepIndex">
                <rect
                  v-for="(count, bin) in column"
                  :key="bin"
                  :x="stepIndex"
                  :y="bins - 1 - bin"
                  width="1.03"
                  height="1.03"
                  :fill="modelsInfo[run.modelId]?.color"
                  :fill-opacity="shade(count)"
                />
              </template>
            </g>
            <!-- B-54: a step with NaN or infinite values; B-53: a step with values beyond the axis. -->
            <rect v-for="step in panel.nanSteps ?? []" :key="`nan-${step}`" :x="step" y="0" width="1" :height="bins" class="plot-nan" />
            <!-- Cut axis: marks at both edges. Full range: the far values themselves, at both ends. -->
            <template v-for="step in panel.outside?.steps ?? []" :key="`out-${step}`">
              <rect :x="step" y="0" width="1" :height="bins / 24" class="plot-outside" />
              <rect :x="step" :y="bins - bins / 24" width="1" :height="bins / 24" class="plot-outside" />
            </template>
            <rect
              v-if="open !== undefined"
              :x="open"
              y="0"
              width="1"
              :height="bins"
              class="plot-open"
              vector-effect="non-scaling-stroke"
            />
          </svg>
          <span v-for="tick in yTicks" :key="`y-${tick.label}`" class="label label--y" :style="{ top: `${tick.at}%` }">
            {{ tick.label }}
          </span>
          <span v-for="tick in xTicks" :key="`x-${tick.label}`" class="label label--x" :style="{ left: `${tick.at}%` }">
            {{ tick.label }}
          </span>
        </div>
      </div>
    </div>

    <!-- What the colour means, and that a step can be opened. -->
    <div class="scale">
      <span>Share of values</span>
      <span>0%</span>
      <span class="scale-bar" :style="{ '--scale-color': scaleColor }"></span>
      <span>{{ percent(peak) }}</span>
      <span v-if="open === undefined" class="scale-hint">
        {{ panel.shownEvery ? 'Click a step to see its histogram, zoom in to see every logged step' : 'Click a step to see its histogram' }}
      </span>
    </div>

    <p v-if="panel.outside" class="note">
      <span class="note-mark note-mark--outside"></span>
      <template v-if="panel.fullRange">
        Full range shown: {{ percent(panel.outside.share, 2) }} of the values lie far from the rest.
      </template>
      <template v-else>
        Axis cut to the main mass. {{ percent(panel.outside.share, 2) }} of the values lie outside, from
        {{ format(panel.outside.min) }} to {{ format(panel.outside.max) }}.
      </template>
      <Button :label="panel.fullRange ? 'Cut to the main mass' : 'Show full range'" variant="text" size="small" />
    </p>
    <p v-if="panel.nanSteps?.length" class="note">
      <span class="note-mark note-mark--nan"></span>
      NaN or infinite values {{ nanText }}. They are not part of the histograms.
    </p>

    <!-- The histogram of one step, opened by a click on the heatmap. -->
    <div v-if="open !== undefined" class="step">
      <header class="step-header">
        <span class="step-title">{{ openTitle }}</span>
        <Button severity="secondary" variant="text" size="small" aria-label="Close histogram" @click="open = undefined">
          <template #icon>
            <X :size="14" />
          </template>
        </Button>
      </header>
      <div class="plot plot--histogram">
        <svg class="plot-svg" :viewBox="`0 0 ${bins} 1`" preserveAspectRatio="none" aria-hidden="true">
          <template v-for="(run, runIndex) in panel.runs" :key="run.modelId">
            <rect
              v-for="(count, bin) in run.counts[open] ?? []"
              :key="bin"
              :x="bin + (runIndex * 0.9) / panel.runs.length + 0.05"
              :y="1 - count / peak"
              :width="0.9 / panel.runs.length"
              :height="count / peak"
              :fill="modelsInfo[run.modelId]?.color"
            />
          </template>
        </svg>
        <span v-for="tick in shareTicks" :key="`s-${tick.label}`" class="label label--y" :style="{ top: `${tick.at}%` }">
          {{ tick.label }}
        </span>
        <span v-for="tick in valueTicks" :key="`v-${tick.label}`" class="label label--x" :style="{ left: `${tick.at}%` }">
          {{ tick.label }}
        </span>
      </div>
    </div>
  </div>
</template>

<script setup lang="ts">
// Static SVG, like DynamicMetricsChart: the app would draw this with Plotly (heatmap and bar).
import { computed, ref } from 'vue'
import { X } from 'lucide-vue-next'
import { Button } from '@/ui'
import type { ModelsInfo } from '@/blocks/DynamicMetrics/DynamicMetrics.vue'
import type { DistributionPanel } from './panels'

const props = defineProps<{ panel: DistributionPanel; modelsInfo: ModelsInfo }>()

// A click on the heatmap opens that step's histogram and × closes it, as in the app; a
// story can show one open from the start.
const open = ref(props.panel.openStep)

function openAt(event: MouseEvent): void {
  const box = (event.currentTarget as SVGElement).getBoundingClientRect()
  const index = Math.floor(((event.clientX - box.left) / box.width) * props.panel.steps.length)
  open.value = Math.min(props.panel.steps.length - 1, Math.max(0, index))
}

const bins = computed(() => props.panel.runs[0]?.counts[0]?.length ?? 1)

// One colour scale for the whole panel, so the heatmaps of two experiments can be compared.
const peak = computed(() => Math.max(...props.panel.runs.flatMap((run) => run.counts.flat()), 0.001))

const scaleColor = computed(() =>
  props.panel.runs.length === 1 ? props.modelsInfo[props.panel.runs[0]!.modelId]?.color : 'var(--p-text-color)',
)

// A gamma below 1 keeps thin tails visible in light experiment colours.
function shade(share: number): number {
  return +Math.pow(share / peak.value, 0.6).toFixed(3)
}

function percent(share: number, digits = 0): string {
  return `${+(share * 100).toFixed(digits)}%`
}

// Gradients are often around 1e-4: plain decimals would read "0, 0, 0" (product:PROP-005 B-52).
function format(value: number): string {
  if (value === 0) return '0'
  const size = Math.abs(value)
  if (size < 0.001 || size >= 10000) return value.toExponential(1).replace('.0e', 'e').replace('e+', 'e')
  return String(+value.toPrecision(3))
}

const massTransform = computed(() => {
  const { outside, fullRange, range } = props.panel
  if (!outside || !fullRange) return undefined
  const whole = outside.max - outside.min
  const top = ((outside.max - range[1]) / whole) * bins.value
  return `translate(0 ${top.toFixed(3)}) scale(1 ${((range[1] - range[0]) / whole).toFixed(4)})`
})

const nanText = computed(() => {
  const found = (props.panel.nanSteps ?? []).map((index) => props.panel.steps[index] ?? 0)
  const first = found[0] ?? 0
  const last = found[found.length - 1] ?? 0
  const text = (step: number) => step.toLocaleString('en-US')
  return found.length > 1 ? `at ${found.length} steps, ${text(first)}–${text(last)}` : `at step ${text(first)}`
})

const shareTicks = computed(() => [
  { label: percent(peak.value), at: 0 },
  { label: percent(peak.value / 2), at: 50 },
  { label: '0%', at: 100 },
])

const openTitle = computed(() =>
  open.value === undefined ? '' : `Step ${(props.panel.steps[open.value] ?? 0).toLocaleString('en-US')}`,
)

const valueTicks = computed(() => {
  const outside = props.panel.fullRange ? props.panel.outside : undefined
  const [min, max] = outside ? [outside.min, outside.max] : props.panel.range
  return [
    { label: format(min), at: 0 },
    { label: format((min + max) / 2), at: 50 },
    { label: format(max), at: 100 },
  ]
})

const yTicks = computed(() => valueTicks.value.map((tick) => ({ label: tick.label, at: 100 - tick.at })))

const xTicks = computed(() => {
  const last = props.panel.steps.length - 1
  return [0, Math.round(last / 2), last].map((index) => ({
    label: (props.panel.steps[index] ?? 0).toLocaleString('en-US'),
    at: ((index + 0.5) / props.panel.steps.length) * 100,
  }))
})
</script>

<style scoped>
.distribution {
  display: flex;
  flex-direction: column;
  gap: 16px;
  font-size: 12px;
  color: var(--p-text-muted-color);
}
.runs {
  display: grid;
  grid-auto-flow: column;
  grid-auto-columns: 1fr;
  gap: 20px;
}
.run {
  display: flex;
  flex-direction: column;
  gap: 8px;
  min-width: 0;
}
.run-name {
  display: flex;
  align-items: center;
  gap: 6px;
}
.run-dot {
  width: 8px;
  height: 8px;
  border-radius: 50%;
}
.plot {
  position: relative;
  height: 180px;
  margin: 2px 0 20px 36px;
}
.plot--histogram {
  height: 110px;
  border-bottom: 2px solid var(--p-content-border-color);
}
.plot-svg--clickable {
  cursor: pointer;
}
.plot-svg {
  display: block;
  width: 100%;
  height: 100%;
}
.plot-open {
  fill: none;
  stroke: var(--p-text-color);
  stroke-width: 2;
}
.label {
  position: absolute;
  line-height: 1;
  white-space: nowrap;
}
.label--y {
  right: calc(100% + 6px);
  transform: translateY(-50%);
}
.label--x {
  top: calc(100% + 6px);
  transform: translateX(-50%);
}
.plot-nan {
  fill: var(--p-message-error-color);
  fill-opacity: 0.3;
}
.plot-outside {
  fill: var(--p-badge-warn-background);
}
.note {
  display: flex;
  align-items: center;
  flex-wrap: wrap;
  gap: 6px;
  padding-left: 36px;
}
.note-mark {
  width: 10px;
  height: 10px;
  border-radius: 2px;
  flex-shrink: 0;
}
.note-mark--outside {
  background-color: var(--p-badge-warn-background);
}
.note-mark--nan {
  background-color: var(--p-message-error-color);
  opacity: 0.5;
}
.scale {
  display: flex;
  align-items: center;
  gap: 8px;
  padding-left: 36px;
}
.scale-bar {
  --scale-color: var(--p-text-color);
  width: 80px;
  height: 8px;
  border-radius: 2px;
  border: 1px solid var(--p-content-border-color);
  background: linear-gradient(to right, transparent, var(--scale-color));
}
.scale-hint {
  margin-left: auto;
}
.step {
  display: flex;
  flex-direction: column;
  gap: 8px;
}
.step-header {
  display: flex;
  align-items: center;
  justify-content: space-between;
}
.step-title {
  color: var(--p-text-color);
}
</style>
