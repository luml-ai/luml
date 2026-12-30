<template>
  <div class="plot-wrapper" :style="{ height }">
    <div ref="plotRef" class="plot" :class="{ invisible: noTime }" data-testid="metric-plot"></div>
    <div
      v-if="hover"
      ref="card"
      class="hover-card"
      role="tooltip"
      :style="{ left: hover.left + 'px' }"
    >
      <p>
        <span
          v-if="hover.rows.length === 1"
          class="dot"
          :style="{ backgroundColor: hover.rows[0]!.color }"
        ></span>
        {{ hover.title }}
      </p>
      <div v-for="row in hover.rows" :key="row.id">
        <p>
          <span
            v-if="hover.rows.length > 1"
            class="dot"
            :style="{ backgroundColor: row.color }"
          ></span>
          <b>{{ row.name }}: {{ row.value }}</b>
        </p>
        <div v-if="row.details" class="details">{{ row.details }}</div>
      </div>
    </div>
    <div v-if="noTime" class="plot-overlay plot-message">
      <span>No time was logged for this metric. </span>
      <span>Switch the X axis to Step to see it.</span>
    </div>
    <div v-else-if="!shown.length && loading" class="plot-overlay">
      <ProgressSpinner style="width: 48px; height: 48px" />
    </div>
    <div v-else-if="!shown.length && failed" class="plot-overlay plot-message">
      Data could not be loaded.
    </div>
  </div>
  <ul v-if="!noTime && (comparison || added.length)" class="legend">
    <template v-if="comparison">
      <li v-for="id in drawnModels" :key="id">
        <span class="dot" :style="{ backgroundColor: modelsInfo[id]?.color }"></span>
        {{ modelsInfo[id]?.name ?? id }}
      </li>
    </template>
    <template v-if="added.length">
      <li v-for="(key, index) in keys" :key="key">
        <svg width="24" height="2" aria-hidden="true">
          <line
            x2="24"
            y1="1"
            y2="1"
            stroke-width="2"
            :stroke="metricColor(index)"
            :stroke-dasharray="metricDash(index)"
          />
        </svg>
        {{ key }}
        <button
          v-if="index"
          type="button"
          :aria-label="'Remove ' + key"
          @click="emit('remove', key)"
        >
          <X :size="12" />
        </button>
      </li>
    </template>
  </ul>
</template>

<script setup lang="ts">
import type { ModelInfo } from '@/interfaces/interfaces'
import type { ExportFormat, PlotState, PlotStatus } from './dynamic-metrics.interface'
import type {
  ChartSeries,
  ChartState,
  ChartSubscription,
  MetricBucketStore,
} from '@/metric-buckets/MetricBucketStore'
import { computed, nextTick, onBeforeUnmount, onMounted, ref, shallowRef, unref, watch } from 'vue'
import { ProgressSpinner } from 'primevue'
import { X } from '@lucide/vue'
import { from } from 'arquero'
import { downloadFileFromBlob, spreadsheetText } from '@/helpers/files'
import { MODELS_COLORS } from '@/constants/colors'
import { useVariableValue } from '@/hooks/useVariableValue'
import { useInView } from '@/hooks/useInView'
import { useTheme } from '@/lib/theme/ThemeProvider'
import { plotlyLineChartLayout } from '@/lib/plotly/layouts'
import { cutStringOnMiddle } from '@/helpers/helpers'
import { plotlyService } from '@/services/PlotlyService'
import type { ExperimentMetricCatalog, ExperimentReadErrorCode } from '@/metric-buckets/types'
import { checkpointMarks, type CopiedBoundary } from '@/lib/metric-charts/checkpoints'
import { readErrorText } from '@/components/experiment-status/readErrorText'
import {
  axisStepRange,
  BAND_OPACITY,
  DARK_BAND_OPACITY,
  bucketAverage,
  bucketBounds,
  bucketBudgetForWidth,
  lineValues,
  timeRange,
  buildBucketTraces,
  maxShownLevel,
  paddedRange,
  requestStepRange,
  visibleValueRange,
  type HoverData,
  type ScatterTrace,
  type SeriesStyle,
  type StepRange,
} from '@/lib/metric-charts/bucketTraces'

const DRAW_ERROR_TEXT = 'Data could not be loaded.'

type Props = {
  store: MetricBucketStore
  catalog?: ExperimentMetricCatalog
  metricName: string
  added?: string[]
  smoothing?: number
  byTime?: boolean
  logScale?: boolean
  modelIds: string[]
  fullRange: StepRange
  modelsInfo: Record<string, ModelInfo>
  height: string
  /** Subscribe only while the plot is near the viewport. */
  lazy?: boolean
}

type Emits = {
  status: [PlotStatus]
  remove: [string]
}

type RelayoutEvent = Record<string, unknown>

type HoverPoint = {
  curveNumber: number
  x: number
  xaxis: { _offset: number; d2p: (x: number) => number }
  data: ScatterTrace
  customdata: HoverData
}

type PlotElement = HTMLDivElement & {
  on?: <T>(event: string, handler: (data: T) => void) => void
}

const props = withDefaults(defineProps<Props>(), { lazy: false, added: () => [] })
const emit = defineEmits<Emits>()

const { getVariablesValues } = useVariableValue()
const theme = useTheme()

const plotRef = ref<PlotElement | null>(null)
const card = ref<HTMLElement | null>(null)
const hover = ref<{
  left: number
  title: string
  rows: (HoverData & { id: string; name: string; color: string })[]
} | null>(null)
const inView = useInView(plotRef, props.lazy)
const shown = shallowRef<ChartSeries[]>([])
// The series of the whole range, kept while zoomed: a pan must find the steps of minutes that
// the zoomed series no longer holds.
let overview: ChartSeries[] = []
const loading = ref(false)
const failed = ref(false)
const errorText = ref<string | null>(null)
/** The user's zoomed x range; null shows the metric's whole range. */
const zoomRange = ref<[number, number] | null>(null)
const budget = ref(bucketBudgetForWidth(0))

let subscription: ChartSubscription | null = null
let shownStore: MetricBucketStore | null = null
let handlersAttached = false
let plotted = false
/** A chart that never got an answer is loading, not final, even while it waits off screen. */
let answered = false
let unmounted = false
/** The series Plotly has finished drawing; states that claim data on screen wait for it. */
let drawnSeries: ChartSeries[] | null = null
let drawFailed = false
let drawGeneration = 0
let resizeObserver: ResizeObserver | null = null
let resizeTimeout: ReturnType<typeof setTimeout> | null = null

const keys = computed(() => [props.metricName, ...props.added])
const byTime = computed(() => props.byTime || keys.value.some((key) => key.startsWith('system/')))
const comparison = computed(() => props.modelIds.length > 1)
const copied = computed<CopiedBoundary | undefined>(() => {
  const rerun = props.catalog?.rerun
  if (comparison.value || rerun?.time_shift_ms == null || props.fullRange.first > rerun.step)
    return undefined
  if (!byTime.value) return { x: rerun.step, rerun }
  // Use the last copied point across the panel, even if a bucket spans the boundary.
  const times = keys.value.map((key) => rerun.copied_ms?.[key] ?? -Infinity)
  const x = Math.max(...times.filter(Number.isFinite)) / 60000
  return Number.isFinite(x) ? { x, rerun } : undefined
})
const drawnModels = computed(() => [
  ...new Set(shown.value.filter((s) => s.buckets.length).map((s) => s.modelId)),
])
const elapsed = computed(() => (byTime.value ? timeRange(shown.value) : null))
const noTime = computed(
  () =>
    byTime.value &&
    !loading.value &&
    !failed.value &&
    shown.value.some((series) => series.buckets.length && !timeRange([series])),
)
const axisRange = computed<[number, number]>(() => {
  if (zoomRange.value) return zoomRange.value
  if (!byTime.value) {
    let { first, last } = props.fullRange
    if (!comparison.value) {
      for (const checkpoint of props.catalog?.checkpoints ?? []) {
        if (checkpoint.exists === false) continue
        first = Math.min(first, checkpoint.step)
        last = Math.max(last, checkpoint.step)
      }
    }
    return axisStepRange({ first, last: Math.max(last, copied.value?.x ?? -Infinity) })
  }
  return axisStepRange(elapsed.value ?? { first: 0, last: 1 })
})
const options = computed(() => ({
  byTime: byTime.value,
  logScale: props.logScale,
  smoothing: props.smoothing,
  rerunStep: copied.value?.rerun.step,
}))

// The store reads steps. On a time zoom refine the buckets that intersect the selected minutes.
const timeZoomSteps = ref<StepRange | null>(null)
const requestRange = computed<StepRange>(() => {
  if (!zoomRange.value) return props.fullRange
  return byTime.value
    ? (timeZoomSteps.value ?? props.fullRange)
    : requestStepRange(zoomRange.value, props.fullRange)
})

function metricDash(index: number) {
  return comparison.value ? [undefined, '6 4', '2 3'][index % 3] : undefined
}

function metricColor(index: number) {
  if (comparison.value) return 'var(--p-text-muted-color)'
  return index ? MODELS_COLORS[index % MODELS_COLORS.length]! : 'var(--p-primary-color)'
}

function styleOf(modelId: string, key: string): SeriesStyle {
  const info = props.modelsInfo[modelId]
  const index = keys.value.indexOf(key)
  const variable = !comparison.value && props.added.length ? metricColor(index) : info?.color
  const [color] = getVariablesValues([variable ?? 'var(--p-primary-color)'])
  const name = info?.name ?? modelId
  const run = name.length > 24 ? cutStringOnMiddle(name, 24) : name
  return {
    id: props.added.length ? JSON.stringify([modelId, key]) : modelId,
    name: !props.added.length ? run : comparison.value ? run + ' · ' + key : key,
    color: color ?? '',
    dash: metricDash(index),
  }
}

function chartErrorText(modelId: string, code: ExperimentReadErrorCode): string {
  const name = props.modelsInfo[modelId]?.name ?? 'An experiment'
  return `${name}: ${readErrorText(code)}`
}

function onState(state: ChartState) {
  answered ||= !state.loading
  shown.value = state.series
  if (!zoomRange.value) overview = state.series
  loading.value = state.loading
  failed.value = state.errors.length > 0
  const [first] = state.errors
  errorText.value = first ? chartErrorText(first.modelId, first.error.code) : null
  emitStatus()
  render()
}

function shownError(): string | null {
  return errorText.value ?? (drawFailed ? DRAW_ERROR_TEXT : null)
}

function chartState(): PlotState {
  if (shownError()) return 'error'
  if (!shown.value.length && (loading.value || !answered)) return 'loading'
  if (drawnSeries !== shown.value) return drawnSeries?.length ? 'provisional' : 'loading'
  if (loading.value || shown.value.some((series) => !series.final)) return 'provisional'
  return 'final'
}

function emitStatus() {
  emit('status', {
    level: maxShownLevel(shown.value),
    loading: loading.value,
    error: shownError(),
    state: chartState(),
  })
}

function syncSubscription() {
  if (!inView.value) {
    closeSubscription()
    return
  }
  if (shownStore !== props.store) {
    closeSubscription()
    // Another provider's data must not stand in for this one's.
    shown.value = []
    shownStore = props.store
  }
  // A new subscription (after scrolling back) keeps what is drawn until better data arrives.
  subscription ??= props.store.subscribe(onState, { series: shown.value })
  subscription.request({
    modelIds: props.modelIds,
    keys: keys.value,
    ...(byTime.value && { includeTime: true }),
    startStep: requestRange.value.first,
    endStep: requestRange.value.last,
    bucketBudget: budget.value,
  })
}

function closeSubscription() {
  if (!subscription) return
  subscription.close()
  subscription = null
  if (loading.value) {
    loading.value = false
    emitStatus()
  }
}

function buildLayout() {
  const [bgColor, borderColor, textColor, gridColor] = getVariablesValues([
    'var(--p-card-background)',
    'var(--p-content-border-color)',
    'var(--p-text-muted-color)',
    'var(--p-datatable-row-background)',
  ])
  const base = plotlyLineChartLayout({
    title: props.metricName,
    bgColor: bgColor ?? '',
    borderColor: borderColor ?? '',
    textColor: textColor ?? '',
    gridColor: gridColor ?? '',
  })
  const [first, last] = axisRange.value
  const values = visibleValueRange(shown.value, { first, last }, options.value)
  const marks = checkpointMarks(
    textColor?.trim() || '#64748b',
    axisRange.value,
    comparison.value || byTime.value ? [] : props.catalog?.checkpoints,
    copied.value,
  )
  return {
    ...base,
    ...marks,
    ...(marks.annotations.length && { margin: { ...base.margin, t: 21, r: 10 } }),
    uirevision: byTime.value ? 'time:' + props.metricName : props.metricName,
    dragmode: 'zoom',
    xaxis: {
      ...base.xaxis,
      range: [first, last],
      autorange: false,
      ticksuffix: byTime.value ? 'm' : '',
    },
    yaxis: {
      ...base.yaxis,
      type: props.logScale ? 'log' : 'linear',
      minorloglabels: 'complete',
      fixedrange: true,
      ...(values && { autorange: false, range: paddedRange(values) }),
    },
  }
}

function traces() {
  const bandAlpha = unref(theme) === 'dark' ? DARK_BAND_OPACITY : BAND_OPACITY
  return buildBucketTraces(shown.value, styleOf, bandAlpha, options.value)
}

async function exportChart(format: ExportFormat) {
  if (noTime.value || !shown.value.some((s) => s.buckets.length) || loading.value || shownError()) {
    throw new Error('Chart unavailable')
  }
  const filename = props.metricName.replace(/[^\p{L}\p{N}_.-]+/gu, '_') || 'chart'
  if (format === 'csv') {
    const [left, right] = axisRange.value
    const rows = shown.value.flatMap((series) => {
      const values = lineValues(series, options.value)
      const experiment = spreadsheetText(props.modelsInfo[series.modelId]?.name ?? series.modelId)
      const metric = spreadsheetText(series.key)
      return series.buckets.flatMap((bucket, i) => {
        const bounds = bucketBounds(bucket, byTime.value)
        if (!bounds || bounds.last < left || bounds.first > right) return []
        return [
          {
            experiment,
            metric,
            first_step: bucket.first_step,
            last_step: bucket.last_step,
            ...(byTime.value && { minutes: (bounds.first + bounds.last) / 2 }),
            count: bucket.count,
            min: bucket.min,
            max: bucket.max,
            value: bucketAverage(bucket),
            ...(props.smoothing && { smoothed: values[i] }),
          },
        ]
      })
    })
    if (!rows.length) throw new Error('No visible values')
    downloadFileFromBlob(new Blob([from(rows).toCSV()], { type: 'text/csv' }), filename + '.csv')
    return
  }
  const layout = buildLayout()
  const data = traces().map((trace) => ({ ...trace, showlegend: trace.hoverinfo !== 'skip' }))
  const figure = {
    data,
    layout: {
      ...layout,
      title: { text: keys.value.join(', ') },
      xaxis: { ...layout.xaxis, title: { text: byTime.value ? 'Time from start' : 'Step' } },
      showlegend: comparison.value || !!props.added.length,
      margin: { l: 60, r: 30, t: 60, b: 60 },
    },
  }
  const Plotly = await plotlyService.getPlotly()
  await Plotly.downloadImage(figure, { format, filename, width: 1200, height: 600 })
}

defineExpose({ exportChart })

async function render() {
  hover.value = null
  const element = plotRef.value
  // A theme change reaches every chart on the page; one never drawn waits until it is near.
  if (!element || (!inView.value && !plotted)) return
  const generation = ++drawGeneration
  const isCurrent = () => !unmounted && plotRef.value === element && generation === drawGeneration
  try {
    const Plotly = await plotlyService.getPlotly()
    if (!isCurrent()) return
    const series = shown.value
    await Plotly.react(element, traces(), buildLayout(), {
      displayModeBar: false,
      responsive: true,
      doubleClick: false,
    })
    plotted = true
    attachHandlers(element)
    if (!isCurrent()) return
    drawnSeries = series
    drawFailed = false
  } catch {
    if (!isCurrent()) return
    drawFailed = true
  }
  emitStatus()
}

function attachHandlers(element: PlotElement) {
  if (handlersAttached || !element.on) return
  handlersAttached = true
  element.on('plotly_hover', onHover)
  element.on('plotly_unhover', () => (hover.value = null))
  element.on('plotly_relayout', onRelayout)
  element.on('plotly_doubleclick', resetZoom)
}

async function onHover({ points }: { points: HoverPoint[] }) {
  const first = points[0]
  if (!first) return
  const { x, xaxis, customdata } = first
  const anchor = xaxis._offset + xaxis.d2p(x)
  // Plotly includes each trace's nearest point, even when it belongs to a different step.
  const rows = points
    .filter((point) => point.x === x && point.customdata.step === customdata.step)
    .sort((a, b) => a.curveNumber - b.curveNumber)
    .map(({ data, customdata }) => ({
      ...customdata,
      id: data.uid,
      name: data.name,
      color: data.line.color,
    }))
  hover.value = {
    left: anchor + 12,
    title: byTime.value ? `${customdata.step} · ${Number(x.toPrecision(6))}m` : customdata.step,
    rows,
  }
  await nextTick()
  if (
    hover.value &&
    card.value &&
    plotRef.value &&
    hover.value.left + card.value.offsetWidth > plotRef.value.clientWidth
  ) {
    hover.value.left = Math.max(0, anchor - card.value.offsetWidth - 12)
  }
}

function onRelayout(event: RelayoutEvent) {
  if (event['xaxis.autorange'] === true) {
    resetZoom()
    return
  }
  const pair = event['xaxis.range']
  const start = Array.isArray(pair) ? pair[0] : event['xaxis.range[0]']
  const end = Array.isArray(pair) ? pair[1] : event['xaxis.range[1]']
  if (typeof start !== 'number' || typeof end !== 'number') return
  if (byTime.value) {
    let first = Infinity
    let last = -Infinity
    for (const series of overview.length ? overview : shown.value) {
      for (const bucket of series.buckets) {
        const bounds = bucketBounds(bucket, true)
        if (!bounds || bounds.last < start || bounds.first > end) continue
        first = Math.min(first, bucket.first_step)
        last = Math.max(last, bucket.last_step)
      }
    }
    timeZoomSteps.value = first <= last ? { first, last } : null
  }
  zoomRange.value = [start, end]
}

function resetZoom() {
  if (zoomRange.value === null) render()
  else zoomRange.value = null
}

async function onResize() {
  const element = plotRef.value
  if (!element) return
  budget.value = bucketBudgetForWidth(element.clientWidth)
  const Plotly = await plotlyService.getPlotly()
  if (!unmounted && plotRef.value === element) Plotly.Plots.resize(element)
}

function observeResize(element: HTMLElement) {
  resizeObserver = new ResizeObserver(() => {
    if (resizeTimeout) clearTimeout(resizeTimeout)
    resizeTimeout = setTimeout(onResize, 100)
  })
  resizeObserver.observe(element)
}

watch(byTime, () => {
  zoomRange.value = null
  timeZoomSteps.value = null
})
watch(
  [inView, () => props.store, () => props.modelIds, keys, byTime, requestRange, budget],
  syncSubscription,
)

watch([zoomRange, options, () => props.catalog], render)
watch(theme, render)

onMounted(() => {
  const element = plotRef.value
  if (!element) return
  budget.value = bucketBudgetForWidth(element.clientWidth)
  observeResize(element)
  syncSubscription()
  // A chart far below the fold creates no Plotly instance until it scrolls near.
  if (inView.value) render()
})

onBeforeUnmount(async () => {
  unmounted = true
  closeSubscription()
  resizeObserver?.disconnect()
  if (resizeTimeout) clearTimeout(resizeTimeout)
  const element = plotRef.value
  if (!element) return
  const Plotly = await plotlyService.getPlotly()
  Plotly.purge?.(element)
})
</script>

<style scoped>
.plot-wrapper {
  position: relative;
  width: 100%;
}

.plot {
  height: 100%;
  width: 100%;
}

.hover-card {
  position: absolute;
  top: 8%;
  pointer-events: none;
  padding: 6px 8px;
  border-radius: 6px;
  border: 1px solid var(--p-content-border-color);
  background: var(--p-content-background);
  color: var(--p-text-muted-color);
  font:
    12px/1.5 Inter,
    sans-serif;
  width: max-content;
  max-width: 100%;
  overflow-wrap: anywhere;
  filter: drop-shadow(0 2px 2px rgb(0 0 0 / 8%)) drop-shadow(0 4px 6px rgb(0 0 0 / 8%));
}
.hover-card p {
  display: flex;
  align-items: center;
  gap: 6px;
  margin: 0;
}
.hover-card b {
  color: var(--p-text-color);
  font-weight: 600;
}
.details {
  white-space: pre-line;
}

.plot-overlay {
  position: absolute;
  inset: 0;
  display: flex;
  align-items: center;
  justify-content: center;
  pointer-events: none;
}

.invisible {
  visibility: hidden;
}
.legend {
  display: flex;
  flex-wrap: wrap;
  gap: 4px 16px;
  padding-left: 36px;
  margin: 8px 0 0;
  list-style: none;
  color: var(--p-text-muted-color);
  font-size: 12px;
}
.legend li {
  display: flex;
  align-items: center;
  gap: 6px;
  overflow-wrap: anywhere;
}
.dot {
  flex-shrink: 0;
  width: 8px;
  height: 8px;
  border-radius: 50%;
}
.legend button {
  display: flex;
  border: none;
  padding: 2px;
  background: none;
  color: inherit;
  cursor: pointer;
}
.plot-message {
  flex-direction: column;
  gap: 4px;
  text-align: center;
  font-size: 14px;
  color: var(--p-text-muted-color);
}
</style>
