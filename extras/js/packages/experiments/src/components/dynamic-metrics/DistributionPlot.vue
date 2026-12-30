<template>
  <div class="distribution">
    <div v-if="runs.length > 1" class="names">
      <span v-for="(run, index) in runs" :key="index">
        <i :style="{ backgroundColor: run.color }" />{{ run.name }}
      </span>
    </div>
    <div v-if="runs.length > 1" class="axes">
      <span>Value axis</span>
      <SelectButton
        v-model="own"
        :options="AXES"
        option-label="label"
        option-value="value"
        :allow-empty="false"
        size="small"
        aria-label="Value axis"
      />
      <span v-if="own">
        Each experiment has its own range and color scale: compare shapes, not positions.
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
      <template v-if="separate">
        <span v-for="(view, index) in views" :key="index" class="peak">
          <i :style="{ backgroundColor: view.run.color }" />{{ percent(view.peak) }}
        </span>
      </template>
      <span v-else>{{ percent(views[0]?.peak ?? 0) }}</span>
      <span v-if="open === undefined" class="hint">{{
        every > 1
          ? 'Click a step to see its histogram, zoom in to see every logged step'
          : 'Click a step to see its histogram'
      }}</span>
      <span v-if="open === undefined && !zoomed">Drag to zoom in</span>
    </div>
    <p v-for="(note, index) in notes" :key="index" class="note">
      <template v-if="note.name">{{ note.name }}.</template>
      <template v-if="full">
        Full range shown: {{ percent(note.outside, 2) }} of the values lie far from the rest.
        <template v-if="note.widened > 1">
          Bins are {{ note.widened }} times wider than in the truncated view, to fit the chart.
        </template>
      </template>
      <template v-else>
        Axis truncated to show the main distribution: {{ percent(note.outside, 2) }} of the values
        lie outside, from {{ format(note.full[0]) }} to {{ format(note.full[1]) }}.
      </template>
      <Button
        v-if="!index"
        :label="full ? 'Show main distribution' : 'Show full range'"
        variant="text"
        size="small"
        @click="full = !full"
      />
    </p>
    <p v-if="zoomed" class="note">
      {{ zoomText }}
      <Button label="Reset zoom" variant="text" size="small" @click="resetZoom" />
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
    <CellChartBubble v-if="bubble" :bubble="bubble">
      <b>{{ bubble.title }}</b
      ><br />{{ bubble.detail }}
    </CellChartBubble>
  </div>
</template>

<script setup lang="ts">
import { computed, onBeforeUnmount, ref, watch } from 'vue'
import { useElementSize } from '@vueuse/core'
import { X } from '@lucide/vue'
import { Button, SelectButton } from 'primevue'
import { plotlyService } from '@/services/PlotlyService'
import { useVariableValue } from '@/hooks/useVariableValue'
import { useTheme } from '@/lib/theme/ThemeProvider'
import type { Rerun } from '@/metric-buckets/types'
import { checkpointMarks } from '@/lib/metric-charts/checkpoints'
import {
  column,
  distributionGrid,
  distributionStats,
  MAX_ROWS,
  ROWS,
  rowPosition,
  sampleDistributions,
  type DistributionRun,
  type Grid,
} from '@/lib/metric-charts/distributions'
import CellChartBubble from './CellChartBubble.vue'

const props = defineProps<{
  runs: DistributionRun[]
  inline?: boolean
  scaled?: boolean
  rerun?: Rerun
}>()
const emit = defineEmits<{ stride: [number]; error: [string] }>()
const theme = useTheme()
const { getVariablesValues } = useVariableValue()
type PlotElement = HTMLDivElement & {
  on(event: 'plotly_click', handler: (data: PlotClick) => void): void
  on(event: 'plotly_relayout', handler: (data: Record<string, unknown>) => void): void
  on(event: 'plotly_doubleclick', handler: () => void): void
  on(event: 'plotly_hover', handler: (data: { points: HoverPoint[] }) => void): void
  on(event: 'plotly_unhover', handler: () => void): void
}
const heatmap = ref<PlotElement>()
const histogram = ref<PlotElement>()
const { width, height } = useElementSize(heatmap)
const open = ref<number>()
const full = ref(false)
const zoom = ref<[number, number]>()
// A value range picked on a chart: one for all on a shared axis, one per experiment otherwise.
const valueZoom = ref<([number, number] | undefined)[]>([])
// In a comparison one axis for all shows where the experiments differ, but squeezes a narrow
// distribution into a line next to a wide one. The panel keeps the choice.
const AXES = [
  { label: 'Shared', value: false },
  { label: 'Own', value: true },
]
const own = defineModel<boolean>('own', { default: false })
const separate = computed(() => own.value && props.runs.length > 1)
// Of all the experiments: the NaN note and the histogram of a step always use these.
const stats = computed(() => distributionStats(props.runs))
const margin = { l: 48, r: 12, t: 10, b: 24 }
const plotHeight = computed(() => (height.value || 210) - margin.t - margin.b)
// A row thinner than a screen pixel would not be drawn.
const rowLimit = computed(() =>
  Math.min(MAX_ROWS, Math.floor(plotHeight.value * (window.devicePixelRatio || 1))),
)
const grid = computed(() => distributionGrid(stats.value, full.value, rowLimit.value))
/** One heatmap each, with the range, rows and color scale it is drawn on. */
const views = computed(() => {
  const count = props.runs.length
  const room = Math.max(1, (width.value || 640) - 60 * count)
  const zoomedGrid = (range: [number, number] | undefined, whole: Grid): Grid =>
    range ? { range, rows: ROWS, widened: 1 } : whole
  if (!separate.value) {
    const picked = valueZoom.value[0]
    const shownGrid = zoomedGrid(picked, grid.value)
    const { shown, peak, every } = sampleDistributions(props.runs, shownGrid, room, zoom.value)
    return shown.map((run) => ({ run, stats: stats.value, grid: shownGrid, picked, peak, every }))
  }
  return props.runs.map((source, index) => {
    const ownStats = distributionStats([source])
    const picked = valueZoom.value[index]
    const ownGrid = zoomedGrid(picked, distributionGrid(ownStats, full.value, rowLimit.value))
    const { shown, peak, every } = sampleDistributions([source], ownGrid, room / count, zoom.value)
    return { run: shown[0]!, stats: ownStats, grid: ownGrid, picked, peak, every }
  })
})
const zoomed = computed(() => !!zoom.value || valueZoom.value.some(Boolean))
const zoomText = computed(() => {
  const picked = valueZoom.value.filter((range) => !!range)
  const [range] = picked
  if (!range) return 'Zoomed in on the steps.'
  if (picked.length > 1) return 'Zoomed in on the values.'
  return `Zoomed in on values from ${format(range[0])} to ${format(range[1])}.`
})
function resetZoom() {
  zoom.value = undefined
  valueZoom.value = []
}
// A picked range belongs to the axis it was picked on.
watch([separate, full], () => {
  valueZoom.value = []
})
const every = computed(() => Math.max(1, ...views.value.map((view) => view.every)))
const notes = computed(() =>
  (separate.value ? views.value : views.value.slice(0, 1))
    .filter((view) => view.stats.outside)
    .map((view) => ({
      name: separate.value ? view.run.name : '',
      outside: view.stats.outside,
      full: view.stats.full,
      widened: view.grid.widened,
    })),
)
watch(every, (n) => emit('stride', n), { immediate: true })

function percent(share: number, digits = 0) {
  const least = 10 ** -digits
  if (digits && share > 0 && share * 100 < least / 2) return `<${least}%`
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
  const hover = (hovertemplate: string) =>
    props.inline ? { hoverinfo: 'none' } : { hovertemplate }
  const color = (key: string, fallback: string) =>
    getVariablesValues(['var(--p-' + key + ')'])[0]?.trim() || fallback
  const background = color('card-background', '#ffffff')
  const base = {
    paper_bgcolor: background,
    plot_bgcolor: background,
    font: { family: 'Inter, sans-serif', size: 12, color: color('text-muted-color', '#64748b') },
    showlegend: false,
    width: width.value || undefined,
    margin,
  }
  const axis = { showgrid: false, zeroline: false, fixedrange: true }
  type Scale = Pick<(typeof views.value)[number], 'stats' | 'grid'> & { picked?: [number, number] }
  const scaleOf = ({ stats: { main, full: whole }, grid: ownGrid, picked }: Scale) => {
    const { rows, range } = ownGrid
    const [low, high] = range
    const [first, last] = picked ?? (full.value ? whole : main)
    // Use bin indices for geometry so even extreme or adjacent floats remain drawable.
    const values = Array.from({ length: rows }, (_, i) => i + 0.5)
    const labels = values.map((v) => format(low * (1 - v / rows) + high * (v / rows)))
    const valueAxis = {
      ...axis,
      range: [0, rows],
      tickvals: [first, first / 2 + last / 2, last].map((v) => rowPosition(v, ownGrid)),
      ticktext: [first, first / 2 + last / 2, last].map(format),
    }
    return { rows, low, high, whole, values, labels, valueAxis }
  }
  // A step's histogram draws every experiment on one axis, whatever the heatmaps use.
  const common = scaleOf({ stats: stats.value, grid: grid.value })
  const data: Record<string, unknown>[] = []
  const layout: Record<string, unknown> = {
    ...base,
    dragmode: 'zoom',
    hovermode: 'closest',
    hoverdistance: 1,
  }
  const shown = views.value.map((view) => view.run)
  const gap = Math.min(0.5 / shown.length, 60 / (width.value || 640))
  const annotations = []
  const shapes: Record<string, unknown>[] = []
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
      shapes.push(...marks.shapes)
      layout.margin = { ...base.margin, t: 21 }
      annotations.push(...marks.annotations)
    }
  }
  for (const [i, view] of views.value.entries()) {
    const { run, peak } = view
    const { points, columns, stride, marks } = run
    const { rows, low, high, whole, values, labels, valueAxis } = scaleOf(view)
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
      fixedrange: false,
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
        ...hover('%{customdata}<br>%{text} · %{z:.2%}<extra></extra>'),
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
          y: marks.flatMap(() => [0, rows, null]),
          line: {
            color: color('message-error-color', '#dc2626'),
            width: Math.max(3, (width.value / shown.length - 60) / points.length),
          },
          opacity: 0.35,
        })
      for (const side of ['above', 'below'] as const) {
        const up = side === 'above'
        if (up ? high >= whole[1] : low <= whole[0]) continue
        shapes.push({
          type: 'line',
          xref: xaxis + ' domain',
          yref: yaxis + ' domain',
          x0: 0,
          x1: 1,
          y0: +up,
          y1: +up,
          line: { color: base.font.color, width: 1, dash: '4px,3px' },
        })
        // Arrows of neighbouring columns merge once they would overlap.
        const pixels = ((width.value || 640) / shown.length - 60) / points.length
        const slot = Math.max(1, Math.ceil(10 / Math.max(0.01, pixels * stride)))
        const groups = new Map<number, number[]>()
        columns.forEach((c, n) => {
          if (!c[side]) return
          const key = Math.floor(n / slot)
          groups.set(key, [...(groups.get(key) ?? []), n])
        })
        if (!groups.size) continue
        const arrows = [...groups.values()].map((group) => {
          const worst = group.reduce((a, b) => (columns[b]![side] > columns[a]![side] ? b : a))
          const extrema = group.map((n) => points[columns[n]!.index]![up ? 'max' : 'min']!)
          const share = percent(columns[worst]![side], 2)
          const edge = format(up ? high : low)
          const limit = format(up ? Math.max(...extrema) : Math.min(...extrema))
          const from = columns[group[0]!]!.step.toLocaleString('en-US')
          const to = columns[group[group.length - 1]!]!.step.toLocaleString('en-US')
          const steps = group.length > 1 ? `Steps ${from}–${to}<br>Up to ` : `Step ${from}<br>`
          return {
            x: group.reduce((sum, n) => sum + columns[n]!.index, 0) / group.length,
            worst,
            text: `${steps}${share} of the values lie ${side} ${edge}, ${up ? 'up' : 'down'} to ${limit}`,
          }
        })
        const inset = (7 * rows) / (exportTitle ? 440 : plotHeight.value)
        data.push({
          type: 'scatter',
          mode: 'markers',
          xaxis,
          yaxis,
          meta: i,
          x: arrows.map((a) => Math.min(points.length - 1, a.x + (stride - 1) / 2)),
          y: arrows.map(() => (up ? rows - inset : inset)),
          customdata: arrows.map((a) => a.worst),
          text: arrows.map((a) => a.text),
          ...hover('%{text}<extra></extra>'),
          marker: {
            color: base.font.color,
            symbol: up ? 'triangle-up' : 'triangle-down',
            size: 7,
            line: { color: background, width: 1 },
          },
        })
      }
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
        y: [0, 0, rows, rows, 0],
        line: { color: color('text-color', '#111827'), width: 2 },
      })
    }
    const point = props.runs[i]!.points.find((p) => p.step === selected)
    if (point)
      bars.push({
        type: 'bar',
        name: run.name,
        x: common.values,
        y: column(point, grid.value).shares,
        marker: { color: runColor },
        customdata: common.labels,
        ...hover('%{customdata} · %{y:.2%}<extra>%{fullData.name}</extra>'),
      })
  }
  const shareAxis = { ...axis, tickformat: '.0%', rangemode: 'tozero' }
  if (exportTitle) {
    layout.title = { text: exportTitle }
    layout.margin = { ...base.margin, t: 85, b: 50 }
    if (bars.length) {
      const n = shown.length + 1
      layout['xaxis' + n] = { ...common.valueAxis, anchor: 'y' + n }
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
  layout.shapes = shapes
  return { data, layout, bars, barLayout: { ...base, xaxis: common.valueAxis, yaxis: shareAxis } }
}

type HoverPoint = {
  data:
    | { type: 'heatmap'; colorscale: [[number, string], [number, string]] }
    | { type: 'bar'; name: string; marker: { color: string } }
    | { type: 'scatter'; marker: { color: string } }
  x: number
  y: number
  z: number
  text: string
  customdata: string
  xaxis: { _offset: number; d2p(x: number): number }
  yaxis: { _offset: number; d2p(y: number): number }
  bbox: { x0: number; x1: number }
}
const bubble = ref<{
  left: number
  right: number
  top: number
  color: string
  title: string
  detail: string
}>()
function attachHover(element: PlotElement) {
  if (!props.inline) return
  element.on('plotly_hover', ({ points: [point] }) => {
    if (!point) return
    const { data, x, y, z, xaxis, yaxis, bbox, text, customdata } = point
    const center = xaxis._offset + xaxis.d2p(x)
    const halfWidth = data.type === 'bar' ? (bbox.x1 - bbox.x0) / 2 : 0
    const share = (value: number) => (value * 100).toFixed(2) + '%'
    const [title, detail] =
      data.type === 'bar'
        ? [data.name, `${customdata} · ${share(y)}`]
        : data.type === 'heatmap'
          ? [customdata.replace('<br>', ' · '), `${text} · ${share(z)}`]
          : text.split('<br>')
    bubble.value = {
      left: center - halfWidth,
      right: center + halfWidth,
      top: element.offsetTop + yaxis._offset + yaxis.d2p(y),
      color: data.type === 'heatmap' ? data.colorscale[1][1] : data.marker.color,
      title: title!,
      detail: detail!,
    }
  })
  element.on('plotly_unhover', () => (bubble.value = undefined))
}

type PlotClick = {
  event?: MouseEvent
  points: {
    data: { meta: number }
    pointNumber: number | [number, number]
    customdata?: unknown
    xaxis: { _offset: number; _length: number }
  }[]
}
function select({ event, points }: PlotClick) {
  const hit = points[0]
  if (!hit) return
  const run = views.value[hit.data.meta]!.run
  const cell = Array.isArray(hit.pointNumber) ? hit.pointNumber[1] : undefined
  const column = run.columns[cell ?? Number(hit.customdata)]
  if (!column) return
  let index = column.index
  // A stripe can be narrower than a sampled column. Hit-test its actual position.
  if (cell !== undefined && event && run.marks.length) {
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
  const pairOf = (axis: string) => {
    const pair = event[axis + '.range']
    const [from, to] = Array.isArray(pair)
      ? pair
      : [event[axis + '.range[0]'], event[axis + '.range[1]']]
    return typeof from === 'number' && typeof to === 'number' ? ([from, to] as const) : null
  }
  let stepsRead = false
  const picked = [...valueZoom.value]
  for (const [i, { run, grid: shownGrid }] of views.value.entries()) {
    const suffix = i ? i + 1 : ''
    if (event['xaxis' + suffix + '.autorange']) zoom.value = undefined
    if (event['yaxis' + suffix + '.autorange']) picked[separate.value ? i : 0] = undefined
    const steps = stepsRead ? null : pairOf('xaxis' + suffix)
    if (steps) {
      stepsRead = true
      const start = run.points[Math.max(0, Math.round(steps[0]))]
      const end = run.points[Math.min(run.points.length - 1, Math.round(steps[1]))]
      if (start && end) zoom.value = [start.step, end.step]
    }
    const rows = pairOf('yaxis' + suffix)
    if (!rows) continue
    // The value axis is drawn in rows of the grid on screen.
    const [low, high] = shownGrid.range
    const value = (row: number) => {
      const share = Math.min(1, Math.max(0, row / shownGrid.rows))
      return low * (1 - share) + high * share
    }
    const range: [number, number] = [value(Math.min(...rows)), value(Math.max(...rows))]
    if (range[0] < range[1]) picked[separate.value ? i : 0] = range
  }
  if (picked.some((range, i) => range !== valueZoom.value[i])) valueZoom.value = picked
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
let histogramAttached = false
let generation = 0
watch(
  [heatmap, width, height, views, open, theme, () => props.rerun],
  async () => {
    const element = heatmap.value
    if (!element) return
    bubble.value = undefined
    const current = ++generation
    try {
      const Plotly = await plotlyService.getPlotly()
      if (current !== generation) return
      const { data, layout, bars, barLayout } = figure()
      const config = { displayModeBar: false, doubleClick: false }
      await Plotly.react(element, data, layout, config)
      if (current !== generation) return
      if (!attached) {
        attachHover(element)
        element.on('plotly_click', select)
        element.on('plotly_relayout', relayout)
        element.on('plotly_doubleclick', resetZoom)
        attached = true
      }
      if (bars.length && histogram.value) {
        await Plotly.react(histogram.value, bars, barLayout, config)
        if (!histogramAttached && histogram.value) {
          attachHover(histogram.value)
          histogramAttached = true
        }
      }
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
  position: relative;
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
.axes,
.peak,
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
.names i,
.peak i {
  width: 8px;
  height: 8px;
  border-radius: 50%;
}
.axes {
  gap: 8px;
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
