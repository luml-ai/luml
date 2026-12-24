<template>
  <div class="panel-chart">
    <!-- "Time from start" needs a time per logged value; a metric logged without it has no line to draw. -->
    <div v-if="noTime" class="chart chart--message">
      <span>No time was logged for this metric.</span>
      <span>Switch the X axis to Step to see it.</span>
    </div>
    <div v-else class="chart">
      <div class="plot">
        <svg class="plot__svg" viewBox="0 0 100 100" preserveAspectRatio="none" aria-hidden="true">
          <line
            v-for="tick in yTicks"
            :key="`grid-${tick}`"
            x1="0"
            x2="100"
            :y1="toY(tick)"
            :y2="toY(tick)"
            class="plot__grid"
            vector-effect="non-scaling-stroke"
          />
          <line x1="0" x2="100" y1="100" y2="100" class="plot__axis" vector-effect="non-scaling-stroke" />
          <!-- A re-run starts with a copy of the first experiment's points: the copied range
               is tinted and ends in a line, so the re-run's own part is told apart. -->
          <template v-if="shownCopied">
            <rect x="0" y="0" :width="toX(shownCopied.step)" height="100" class="plot__copied" />
            <line
              :x1="toX(shownCopied.step)"
              :x2="toX(shownCopied.step)"
              y1="0"
              y2="100"
              class="plot__copied-end"
              vector-effect="non-scaling-stroke"
            />
          </template>
          <!-- product:PROP-005 B-62: a mark at every step that has a checkpoint. -->
          <line
            v-for="step in shownCheckpoints"
            :key="`checkpoint-${step}`"
            :x1="toX(step)"
            :x2="toX(step)"
            y1="0"
            y2="100"
            class="plot__checkpoint"
            vector-effect="non-scaling-stroke"
          />
          <template v-if="settings.smoothing > 0">
            <polyline
              v-for="line in lines"
              :key="`raw-${line.key}`"
              :points="points(line.xs, line.raw)"
              :stroke="line.color"
              class="plot__line plot__line--raw"
              vector-effect="non-scaling-stroke"
            />
          </template>
          <polyline
            v-for="line in lines"
            :key="line.key"
            :points="points(line.xs, line.ys)"
            :stroke="line.color"
            :stroke-dasharray="line.dash"
            class="plot__line"
            vector-effect="non-scaling-stroke"
          />
        </svg>
        <span
          v-for="step in shownCheckpoints"
          :key="`flag-${step}`"
          v-tooltip.top="`Checkpoint at step ${step.toLocaleString('en-US')}`"
          class="checkpoint-flag"
          :style="{ left: `${toX(step)}%` }"
        >
          <Flag :size="10" />
        </span>
        <span
          v-if="shownCopied"
          v-tooltip.top="copiedTooltip"
          class="checkpoint-flag"
          :style="{ left: `${toX(shownCopied.step)}%` }"
        >
          <History :size="10" />
        </span>
        <span v-for="tick in yTicks" :key="`y-${tick}`" class="label label--y" :style="{ top: `${toY(tick)}%` }">
          {{ formatTick(tick) }}
        </span>
        <span v-for="tick in xTicks" :key="`x-${tick}`" class="label label--x" :style="{ left: `${toX(tick)}%` }">
          {{ byTime && tick > 0 ? `${formatTick(tick)}m` : formatTick(tick) }}
        </span>
      </div>
    </div>
    <ul v-if="!noTime && (severalRuns || metrics.length > 1)" class="legend">
      <template v-if="severalRuns">
        <li v-for="series in metrics[0]?.series ?? []" :key="series.modelId" class="legend-item">
          <span class="legend-dot" :style="{ backgroundColor: modelsInfo[series.modelId]?.color }"></span>
          {{ modelsInfo[series.modelId]?.name }}
        </li>
      </template>
      <li v-for="(metric, index) in metrics.length > 1 ? metrics : []" :key="metric.name" class="legend-item">
        <svg class="legend-swatch" viewBox="0 0 24 2" aria-hidden="true">
          <line x1="0" x2="24" y1="1" y2="1" :stroke="legendColor(index)" :stroke-dasharray="metricDash(index)" />
        </svg>
        {{ metric.name }}
        <button v-if="index > 0" type="button" class="legend-remove" :aria-label="`Remove ${metric.name}`">
          <X :size="12" />
        </button>
      </li>
    </ul>
  </div>
</template>

<script setup lang="ts">
// Fork of blocks/DynamicMetrics/DynamicMetricsChart.vue (the static stand-in for the Plotly
// line chart) with what product:PROP-005 B-34 and B-35 add: smoothing with the logged line
// kept faint behind, a log scale, time from the start on the X axis, several metrics, and a
// legend of the experiments when several are drawn.
import { computed } from 'vue'
import { Flag, History, X } from 'lucide-vue-next'
import type { ModelsInfo } from '@/blocks/DynamicMetrics/DynamicMetrics.vue'
import type { ChartMetric, ChartSettings } from './panels'

type Props = {
  metrics: ChartMetric[]
  modelsInfo: ModelsInfo
  settings: ChartSettings
  logScale?: boolean
  /** System metrics: always over time, whatever the toolbar says (product:PROP-005 B-42). */
  timeOnly?: boolean
  /** Steps that have a checkpoint (product:PROP-005 B-62). */
  checkpoints?: number[]
  /** A re-run: points up to `step` are a copy of the experiment `name`'s. */
  rerunOf?: { name: string; step: number }
}

const props = defineProps<Props>()

const METRIC_COLORS = ['var(--p-primary-color)', 'var(--p-charts-color-2)', 'var(--p-charts-color-3)']
const METRIC_DASHES = [undefined, '6 4', '2 3']

const byTime = computed(() => props.timeOnly || props.settings.xAxis === 'time')
const noTime = computed(() => byTime.value && props.metrics.some((metric) => metric.series.some((series) => !series.seconds)))

// Checkpoints are logged with a step, so they are marked on the step axis only.
const shownCheckpoints = computed(() => (byTime.value ? [] : (props.checkpoints ?? [])))

// Marked on the step axis, for one experiment: in a comparison the lines are told apart by colour.
const shownCopied = computed(() => (byTime.value || severalRuns.value ? undefined : props.rerunOf))
const copiedTooltip = computed(() =>
  shownCopied.value
    ? `Steps up to ${shownCopied.value.step.toLocaleString('en-US')} are copied from ${shownCopied.value.name}. Later steps are this re-run's own.`
    : '',
)

const severalRuns = computed(() => (props.metrics[0]?.series.length ?? 0) > 1)

// One experiment: a colour per metric. Several: the experiment's colour, a dash per metric.
function metricDash(index: number): string | undefined {
  return severalRuns.value ? METRIC_DASHES[index % METRIC_DASHES.length] : undefined
}

function legendColor(index: number): string {
  return severalRuns.value ? 'var(--p-text-muted-color)' : METRIC_COLORS[index % METRIC_COLORS.length]!
}

function smooth(values: number[], weight: number): number[] {
  let last = values[0] ?? 0
  return values.map((value) => (last = last * weight + value * (1 - weight)))
}

const lines = computed(() =>
  props.metrics.flatMap((metric, index) =>
    metric.series.map((series) => ({
      key: `${metric.name}-${series.modelId}`,
      xs: byTime.value && series.seconds ? series.seconds.map((value) => value / 60) : series.x,
      raw: series.y,
      ys: smooth(series.y, props.settings.smoothing),
      color:
        severalRuns.value || props.metrics.length === 1
          ? props.modelsInfo[series.modelId]?.color
          : METRIC_COLORS[index % METRIC_COLORS.length],
      dash: metricDash(index),
    })),
  ),
)

function niceStep(range: number, targetTicks: number): number {
  const rough = range / targetTicks
  const magnitude = 10 ** Math.floor(Math.log10(rough))
  const multiplier = [1, 2, 5, 10].find((candidate) => candidate * magnitude >= rough) ?? 10
  return multiplier * magnitude
}

function ticksBetween(min: number, max: number, step: number): number[] {
  const ticks: number[] = []
  for (let tick = Math.ceil(min / step) * step; tick <= max + step * 1e-9; tick += step) {
    ticks.push(+tick.toFixed(6))
  }
  return ticks
}

const xRange = computed(() => {
  const xs = lines.value.flatMap((line) => line.xs)
  return { min: Math.min(...xs), max: Math.max(...xs) }
})

const yRange = computed(() => {
  const ys = lines.value.flatMap((line) => (props.settings.smoothing > 0 ? [...line.raw, ...line.ys] : line.ys))
  const min = Math.min(...ys)
  const max = Math.max(...ys)
  if (props.logScale) return { min: min * 0.9, max: max * 1.1 }
  const padding = (max - min || 1) * 0.05
  return { min: min - padding, max: max + padding }
})

const xTicks = computed(() => {
  const { min, max } = xRange.value
  return ticksBetween(min, max, niceStep(max - min || 1, 5))
})

const yTicks = computed(() => {
  const { min, max } = yRange.value
  if (!props.logScale) return ticksBetween(min, max, niceStep(max - min, 6))
  const ticks: number[] = []
  for (let power = Math.floor(Math.log10(min)); power <= Math.ceil(Math.log10(max)); power++) {
    for (const multiplier of [1, 2, 5]) {
      const tick = multiplier * 10 ** power
      if (tick >= min && tick <= max) ticks.push(+tick.toPrecision(2))
    }
  }
  return ticks
})

function toX(value: number): number {
  const { min, max } = xRange.value
  return max === min ? 50 : ((value - min) / (max - min)) * 100
}

function toY(value: number): number {
  const { min, max } = yRange.value
  const position = props.logScale
    ? (Math.log10(value) - Math.log10(min)) / (Math.log10(max) - Math.log10(min))
    : (value - min) / (max - min)
  return 100 - position * 100
}

function points(xs: number[], ys: number[]): string {
  return xs.map((x, index) => `${toX(x)},${toY(ys[index]!)}`).join(' ')
}

function formatTick(value: number): string {
  return String(+value.toPrecision(4))
}
</script>

<style scoped>
.panel-chart {
  display: flex;
  flex-direction: column;
  gap: 8px;
  font-family: Inter, sans-serif;
  font-size: 12px;
  color: var(--p-text-muted-color);
}
.chart {
  position: relative;
  height: 200px;
  width: 100%;
}
.plot {
  position: absolute;
  inset: 2px 0 20px 36px;
}
.plot__svg {
  display: block;
  width: 100%;
  height: 100%;
  overflow: visible;
}
.plot__grid {
  stroke: var(--p-datatable-row-background);
  stroke-width: 2;
}
.plot__axis {
  stroke: var(--p-content-border-color);
  stroke-width: 2;
}
.plot__checkpoint {
  stroke: var(--p-text-muted-color);
  stroke-width: 1;
  stroke-dasharray: 3 3;
}
.plot__copied {
  fill: var(--p-text-muted-color);
  opacity: 0.04;
}
.plot__copied-end {
  stroke: var(--p-text-muted-color);
  stroke-width: 1;
  stroke-dasharray: 6 4;
}
.checkpoint-flag {
  position: absolute;
  bottom: 100%;
  transform: translateX(-1px);
  line-height: 1;
  color: var(--p-text-muted-color);
}
.plot__line {
  fill: none;
  stroke-width: 2;
  stroke-linejoin: round;
}
.plot__line--raw {
  stroke-width: 1;
  opacity: 0.3;
}
.chart--message {
  display: flex;
  flex-direction: column;
  align-items: center;
  justify-content: center;
  gap: 4px;
  font-size: 14px;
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
.legend {
  display: flex;
  flex-wrap: wrap;
  gap: 4px 16px;
  padding-left: 36px;
  list-style: none;
}
.legend-item {
  display: flex;
  align-items: center;
  gap: 6px;
}
.legend-dot {
  width: 8px;
  height: 8px;
  border-radius: 50%;
}
.legend-remove {
  display: flex;
  padding: 2px;
  border: none;
  border-radius: 4px;
  background: none;
  color: inherit;
  cursor: pointer;
}
.legend-swatch {
  width: 24px;
  height: 2px;
  stroke-width: 2;
  overflow: visible;
}
</style>
