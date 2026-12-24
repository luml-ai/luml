<template>
  <div class="distribution">
    <div v-if="runs.length > 1" class="names">
      <span v-for="(run, index) in runs" :key="index">
        <i :style="{ backgroundColor: run.color }" />{{ run.name }}
      </span>
    </div>
    <div ref="heatmap" class="heatmap" :class="{ scaled }"></div>
    <div class="scale">
      <span>Share of values</span>
      <span>0%</span>
      <span
        class="scale-bar"
        :style="{ '--scale-color': runs.length === 1 ? runs[0]?.color : 'var(--p-text-color)' }"
      ></span>
      <span>{{ percent(sample.peak) }}</span>
      <span v-if="open === undefined" class="hint">{{
        sample.every > 1
          ? 'Click a step to see its histogram, zoom in to see every logged step'
          : 'Click a step to see its histogram'
      }}</span>
    </div>
    <p v-if="stats.outside" class="note">
      <i class="outside"></i>
      <template v-if="full">
        Full range shown: {{ percent(stats.outside, 2) }} of the values lie far from the rest.
      </template>
      <template v-else>
        Axis cut to the main mass. {{ percent(stats.outside, 2) }} of the values lie outside, from
        {{ format(stats.full[0]) }} to {{ format(stats.full[1]) }}.
      </template>
      <Button
        :label="full ? 'Cut to the main mass' : 'Show full range'"
        variant="text"
        size="small"
        @click="full = !full"
      />
    </p>
    <p v-if="stats.invalid.length" class="note">
      <i class="invalid"></i>
      NaN or infinite values {{ invalidText }}. They are not part of the histograms.
    </p>
    <div v-show="open !== undefined">
      <header>
        <span>Step {{ open?.toLocaleString('en-US') }}</span>
        <Button
          severity="secondary"
          variant="text"
          size="small"
          aria-label="Close histogram"
          @click="open = undefined"
        >
          <template #icon><X :size="14" /></template>
        </Button>
      </header>
      <div ref="histogram" class="histogram"></div>
    </div>
  </div>
</template>

<script setup lang="ts">
import { computed, onBeforeUnmount, ref, watch } from 'vue'
import { useElementSize } from '@vueuse/core'
import { X } from '@lucide/vue'
import { Button } from 'primevue'
import { plotlyService } from '@/services/PlotlyService'
import { useVariableValue } from '@/hooks/useVariableValue'
import { useTheme } from '@/lib/theme/ThemeProvider'
import type { Rerun } from '@/metric-buckets/types'
import { checkpointMarks } from '@/lib/metric-charts/checkpoints'
import {
  column,
  distributionStats,
  ROWS,
  sampleDistributions,
  type DistributionRun,
} from '@/lib/metric-charts/distributions'

const props = defineProps<{ runs: DistributionRun[]; scaled?: boolean; rerun?: Rerun }>()
const emit = defineEmits<{ stride: [number]; error: [string] }>()
const theme = useTheme()
const { getVariablesValues } = useVariableValue()
const heatmap = ref<
  HTMLDivElement & {
    on(event: 'plotly_click', handler: (data: PlotClick) => void): void
    on(event: 'plotly_relayout', handler: (data: Record<string, unknown>) => void): void
    on(event: 'plotly_doubleclick', handler: () => void): void
  }
>()
const histogram = ref<HTMLDivElement>()
const { width, height } = useElementSize(heatmap)
const open = ref<number>()
const full = ref(false)
const zoom = ref<[number, number]>()
const stats = computed(() => distributionStats(props.runs))
const range = computed(() => (full.value ? stats.value.full : stats.value.main))
const sample = computed(() =>
  sampleDistributions(
    props.runs,
    range.value,
    Math.max(1, (width.value || 640) - 60 * props.runs.length),
    zoom.value,
  ),
)
watch(
  () => sample.value.every,
  (n) => emit('stride', n),
  { immediate: true },
)

function percent(share: number, digits = 0) {
  return `${+(share * 100).toFixed(digits)}%`
}
function format(value: number) {
  const size = Math.abs(value)
  if (size && (size < 0.001 || size >= 10000))
    return value.toExponential(1).replace('.0e', 'e').replace('e+', 'e')
  return String(+value.toPrecision(3))
}
const invalidText = computed(() => {
  const steps = stats.value.invalid
  const first = steps[0]?.toLocaleString('en-US')
  return steps.length === 1
    ? `at step ${first}`
    : `at ${steps.length} steps, ${first}–${steps[steps.length - 1]?.toLocaleString('en-US')}`
})

function figure(exportTitle?: string) {
  const color = (key: string, fallback: string) =>
    getVariablesValues(['var(--p-' + key + ')'])[0]?.trim() || fallback
  const background = color('card-background', '#ffffff')
  const base = {
    paper_bgcolor: background,
    plot_bgcolor: background,
    font: { family: 'Inter, sans-serif', size: 12, color: color('text-muted-color', '#64748b') },
    showlegend: false,
    width: width.value || undefined,
    margin: { l: 48, r: 12, t: 6, b: 24 },
  }
  const [low, high] = range.value
  // Use bin indices for geometry so even extreme or adjacent floats remain drawable.
  const values = Array.from({ length: ROWS }, (_, i) => i + 0.5)
  const labels = values.map((v) => format(low * (1 - v / ROWS) + high * (v / ROWS)))
  const axis = { showgrid: false, zeroline: false, fixedrange: true }
  const valueAxis = {
    ...axis,
    range: [0, ROWS],
    tickvals: [0, ROWS / 2, ROWS],
    ticktext: [low, low / 2 + high / 2, high].map(format),
  }
  const data: Record<string, unknown>[] = []
  const layout: Record<string, unknown> = { ...base, dragmode: 'zoom', hovermode: 'closest' }
  const { shown, peak } = sample.value
  const gap = Math.min(0.5 / shown.length, 60 / (width.value || 640))
  const annotations = []
  const bars = []
  const { rerun } = props
  if (shown.length === 1 && rerun?.time_shift_ms != null) {
    const all = props.runs[0]!.points
    const later = all.findIndex((point) => point.step > rerun.step)
    const copied = all[(later < 0 ? all.length : later) - 1]
    const { points, stride } = shown[0]!
    const index = copied ? points.indexOf(copied) : -1
    if (index >= 0) {
      // The sampled column containing the last copied point ends half a step before the next.
      const x = Math.min(points.length, (Math.floor(index / stride) + 1) * stride) - 0.5
      const marks = checkpointMarks(base.font.color, [-0.5, points.length - 0.5], [], { x, rerun })
      layout.shapes = marks.shapes
      layout.margin = { ...base.margin, t: 21 }
      annotations.push(...marks.annotations)
    }
  }
  for (const [i, run] of shown.entries()) {
    const { points, columns, stride, marks } = run
    const runColor = getVariablesValues([run.color])[0]?.trim() || '#2673fd'
    const suffix = i ? String(i + 1) : ''
    const xaxis = 'x' + suffix
    const yaxis = 'y' + suffix
    const domain = [(i * (1 + gap)) / shown.length, ((i + 1) * (1 + gap)) / shown.length - gap]
    const ticks = [...new Set([0, Math.floor(points.length / 2), points.length - 1])]
    layout['xaxis' + suffix] = {
      ...axis,
      anchor: yaxis,
      domain,
      fixedrange: false,
      range: [-0.5, Math.max(1, points.length) - 0.5],
      tickvals: points.length ? ticks : [],
      ticktext: ticks.map((n) => points[n]?.step.toLocaleString('en-US')),
    }
    layout['yaxis' + suffix] = {
      ...valueAxis,
      anchor: xaxis,
      domain: exportTitle && open.value !== undefined ? [0.45, 1] : [0, 1],
    }
    if (exportTitle && shown.length > 1)
      annotations.push({
        xref: 'paper',
        yref: 'paper',
        x: (domain[0]! + domain[1]!) / 2,
        y: 1.04,
        text: run.name,
        showarrow: false,
        font: { color: runColor },
      })
    if (columns.length) {
      const steps = columns.map(({ index, step }) => {
        const { nan_count, inf_count } = points[index]!
        return nan_count || inf_count
          ? `Step ${step}<br>NaN: ${nan_count} · Infinite: ${inf_count}`
          : `Step ${step}`
      })
      data.push({
        type: 'heatmap',
        xaxis,
        yaxis,
        meta: i,
        x0: (stride - 1) / 2,
        dx: stride,
        y: values,
        z: values.map((_, row) => columns.map((c) => c.shares[row])),
        customdata: values.map(() => steps),
        text: labels.map((label) => steps.map(() => label)),
        hovertemplate: '%{customdata}<br>%{text} · %{z:.2%}<extra></extra>',
        colorscale: [
          [0, background],
          [1, runColor],
        ],
        zmin: 0,
        zmax: peak || 1,
        showscale: false,
      })
      // Stroke all nonfinite steps, even ones that don't supply a heatmap column.
      if (marks.length)
        data.push({
          type: 'scatter',
          mode: 'lines',
          xaxis,
          yaxis,
          hoverinfo: 'skip',
          x: marks.flatMap((n) => [n, n, null]),
          y: marks.flatMap(() => [0, ROWS, null]),
          line: {
            color: color('message-error-color', '#dc2626'),
            width: Math.max(3, (width.value / shown.length - 60) / points.length),
          },
          opacity: 0.35,
        })
      const edges = columns.flatMap((c) => [
        ...(c.above ? [{ x: c.index, y: ROWS }] : []),
        ...(c.below ? [{ x: c.index, y: 0 }] : []),
      ])
      if (edges.length)
        data.push({
          type: 'scatter',
          mode: 'markers',
          xaxis,
          yaxis,
          hoverinfo: 'skip',
          x: edges.map((e) => Math.min(points.length - 1, e.x + (stride - 1) / 2)),
          y: edges.map((e) => e.y),
          marker: { color: color('badge-warn-background', '#f59e0b'), symbol: 'square', size: 9 },
        })
    }
    const selected = open.value
    if (selected === undefined) continue
    const index = points.findIndex((p) => p.step === selected)
    if (index >= 0) {
      const half = Math.max(0.5, points.length / Math.max(1, width.value / shown.length - 60))
      data.push({
        type: 'scatter',
        mode: 'lines',
        xaxis,
        yaxis,
        hoverinfo: 'skip',
        x: [index - half, index + half, index + half, index - half, index - half],
        y: [0, 0, ROWS, ROWS, 0],
        line: { color: color('text-color', '#111827'), width: 2 },
      })
    }
    const point = props.runs[i]!.points.find((p) => p.step === selected)
    if (point)
      bars.push({
        type: 'bar',
        name: run.name,
        x: values,
        y: column(point, range.value).shares,
        marker: { color: runColor },
        customdata: labels,
        hovertemplate: '%{customdata} · %{y:.2%}<extra>%{fullData.name}</extra>',
      })
  }
  const shareAxis = { ...axis, tickformat: '.0%', rangemode: 'tozero' }
  if (exportTitle) {
    layout.title = { text: exportTitle }
    layout.margin = { ...base.margin, t: 85, b: 50 }
    if (bars.length) {
      const n = shown.length + 1
      layout['xaxis' + n] = { ...valueAxis, anchor: 'y' + n }
      layout['yaxis' + n] = { ...shareAxis, anchor: 'x' + n, domain: [0, 0.28] }
      data.push(...bars.map((bar) => ({ ...bar, xaxis: 'x' + n, yaxis: 'y' + n })))
      annotations.push({
        xref: 'paper',
        yref: 'paper',
        x: 0,
        y: 0.33,
        text: 'Step ' + open.value,
        showarrow: false,
      })
    }
  }
  layout.annotations = annotations
  return { data, layout, bars, barLayout: { ...base, xaxis: valueAxis, yaxis: shareAxis } }
}

type PlotClick = {
  event?: MouseEvent
  points: {
    data: { meta: number }
    pointNumber: [number, number]
    xaxis: { _offset: number; _length: number }
  }[]
}
function select({ event, points }: PlotClick) {
  const hit = points[0]
  if (!hit) return
  const run = sample.value.shown[hit.data.meta]!
  const column = run.columns[hit.pointNumber[1]]
  if (!column) return
  let index = column.index
  // A stripe can be narrower than a sampled column. Hit-test its actual position.
  if (event && run.marks.length) {
    const x = event.clientX - heatmap.value!.getBoundingClientRect().left - hit.xaxis._offset
    const pixels = hit.xaxis._length / run.points.length
    let nearest = Math.max(3, pixels / 2)
    for (const mark of run.marks) {
      const distance = Math.abs((mark + 0.5) * pixels - x)
      if (distance <= nearest) {
        nearest = distance
        index = mark
      }
    }
  }
  open.value = run.points[index]!.step
}

function relayout(event: Record<string, unknown>) {
  for (const [i, run] of sample.value.shown.entries()) {
    const axis = 'xaxis' + (i ? i + 1 : '')
    if (event[axis + '.autorange']) zoom.value = undefined
    const pair = event[axis + '.range']
    const left = Array.isArray(pair) ? pair[0] : event[axis + '.range[0]']
    const right = Array.isArray(pair) ? pair[1] : event[axis + '.range[1]']
    if (typeof left !== 'number' || typeof right !== 'number') continue
    const start = run.points[Math.max(0, Math.round(left))]
    const end = run.points[Math.min(run.points.length - 1, Math.round(right))]
    if (start && end) zoom.value = [start.step, end.step]
    break
  }
}

async function exportImage(format: 'png' | 'svg', filename: string, title: string) {
  const Plotly = await plotlyService.getPlotly()
  const { data, layout } = figure(title)
  await Plotly.downloadImage(
    { data, layout },
    { format, filename, width: 1200, height: open.value === undefined ? 600 : 900 },
  )
}
defineExpose({ exportImage })

let attached = false
let generation = 0
watch(
  [heatmap, width, height, sample, open, theme, () => props.rerun],
  async () => {
    const element = heatmap.value
    if (!element) return
    const current = ++generation
    try {
      const Plotly = await plotlyService.getPlotly()
      if (current !== generation) return
      const { data, layout, bars, barLayout } = figure()
      const config = { displayModeBar: false, doubleClick: false }
      await Plotly.react(element, data, layout, config)
      if (current !== generation) return
      if (!attached) {
        element.on('plotly_click', select)
        element.on('plotly_relayout', relayout)
        element.on('plotly_doubleclick', () => {
          zoom.value = undefined
        })
        attached = true
      }
      if (bars.length) await Plotly.react(histogram.value, bars, barLayout, config)
    } catch {
      if (current === generation) emit('error', 'Data could not be loaded.')
    }
  },
  { flush: 'post' },
)

onBeforeUnmount(() => {
  generation++
  const elements = [heatmap.value, histogram.value]
  void plotlyService
    .getPlotly()
    .then((plotly) =>
      elements.forEach((element) => {
        if (element) plotly.purge(element)
      }),
    )
    .catch(() => {})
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
.names {
  display: grid;
  grid-auto-flow: column;
  grid-auto-columns: 1fr;
  gap: 20px;
}
.names span,
header,
.note,
.scale {
  display: flex;
  align-items: center;
  gap: 6px;
  flex-wrap: wrap;
}
.names span {
  overflow-wrap: anywhere;
}
i {
  width: 10px;
  height: 10px;
  border-radius: 2px;
  flex-shrink: 0;
}
.names i {
  width: 8px;
  height: 8px;
  border-radius: 50%;
}
.heatmap {
  height: 210px;
}
.heatmap.scaled {
  height: 54vh;
}
.heatmap :deep(.nsewdrag) {
  cursor: pointer;
}
.histogram {
  height: 140px;
}
header {
  justify-content: space-between;
  color: var(--p-text-color);
}
.note,
.scale {
  padding-left: 36px;
}
.invalid {
  background: var(--p-message-error-color);
  opacity: 0.5;
}
.outside {
  background: var(--p-badge-warn-background);
}
.scale {
  gap: 8px;
}
.scale-bar {
  width: 80px;
  height: 8px;
  border-radius: 2px;
  border: 1px solid var(--p-content-border-color);
  background: linear-gradient(to right, transparent, var(--scale-color));
}
.hint {
  margin-left: auto;
}
</style>
