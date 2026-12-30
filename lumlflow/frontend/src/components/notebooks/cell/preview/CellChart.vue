<template>
  <div class="cell-chart">
    <p v-if="!shown.length" class="empty">No metrics selected</p>
    <p v-else-if="section.kind === 'lines' && byTime" class="empty">
      No time was logged for this metric. Switch the X axis to Step to see it.
    </p>
    <div v-else ref="containerRef" class="chart"></div>
    <CellChartBubble v-if="bubble" :bubble="bubble">
      <b>{{ bubble.name }}</b
      >: {{ bubble.value }}
    </CellChartBubble>
  </div>
</template>

<script setup lang="ts">
import type { CellChartProps } from './preview.interface'
import { computed, ref } from 'vue'
import { CellChartBubble, smoothValues } from '@luml/experiments'
import { useDownload } from '@/hooks/useDownload'
import { loadPlotly } from '@/plotly/plotly'
import { usePlotlyChart } from '@/composables/usePlotlyChart'
import { baseChartLayout, chartColor } from '@/plotly/plotly.const'

const props = defineProps<CellChartProps>()

const containerRef = ref<HTMLElement | null>(null)

const metrics = computed(() =>
  props.section.kind === 'lines'
    ? props.section.series.map((series, index) => ({ name: series.name, color: chartColor(index) }))
    : props.section.entries.map(([name], index) => ({ name, color: chartColor(index) })),
)

const shown = computed(() =>
  metrics.value
    .map((metric, index) => ({ ...metric, index }))
    .filter(({ index }) => !props.hidden.has(index)),
)

const lines = computed(() => {
  const section = props.section
  if (section.kind !== 'lines') return []
  return shown.value.map(({ index, name, color }) => {
    const points = section.series[index]!.points
    const raw = points.map(([, value]) => value)
    return { name, color, points, raw, values: smoothValues(raw, props.smoothing) }
  })
})

const data = computed(() => {
  const section = props.section
  if (section.kind === 'lines') {
    return lines.value.flatMap(({ name, color, points, raw, values }) => {
      const line = {
        type: 'scatter',
        hoverinfo: 'none',
        mode: 'lines',
        name,
        line: { color },
        x: points.map(([at]) => at),
        y: values,
      }
      if (!props.smoothing) return [line]
      return [{ ...line, y: raw, opacity: 0.3, showlegend: false, hoverinfo: 'skip' }, line]
    })
  }
  return [
    {
      type: 'bar',
      hoverinfo: 'none',
      x: shown.value.map(({ name }) => name),
      y: shown.value.map(({ index }) => section.entries[index]?.[1] ?? null),
      marker: { color: shown.value.map(({ color }) => color) },
    },
  ]
})
const hover = usePlotlyChart(
  containerRef,
  () => data.value,
  () => ({ ...baseChartLayout(), barcornerradius: 4 }),
)

const bubble = computed(() => {
  if (!hover.value) return null
  const { data, pointNumber, x, y, xaxis, yaxis, bbox } = hover.value
  // Axis pixels are local to the plot even inside a zoomed canvas card.
  const center = xaxis._offset + xaxis.d2p(x)
  const halfWidth = data.type === 'bar' ? (bbox.x1 - bbox.x0) / 2 : 0
  return {
    left: center - halfWidth,
    right: center + halfWidth,
    top: yaxis._offset + yaxis.d2p(y),
    name: data.type === 'bar' ? x : data.name,
    color: data.type === 'bar' ? data.marker.color[pointNumber] : data.line.color,
    value: y,
  }
})

const { download } = useDownload()

async function exportChart(format: 'png' | 'svg' | 'csv') {
  const section = props.section
  if (section.kind !== 'lines') return
  const filename = (section.title || section.series[0]?.name || 'chart').replace(
    /[^\p{L}\p{N}_.-]+/gu,
    '_',
  )
  if (format === 'csv') {
    const rows = [props.smoothing ? 'metric,step,value,smoothed' : 'metric,step,value']
    for (const { name, points, values } of lines.value) {
      const safe = /^\s*[=+@-]/.test(name) ? "'" + name : name
      const label = '"' + safe.replace(/"/g, '""') + '"'
      for (const [index, [step, value]] of points.entries()) {
        if (!Number.isFinite(step) || (value !== null && !Number.isFinite(value))) {
          throw new Error('Invalid chart point')
        }
        const smoothed = props.smoothing ? ',' + (values[index] ?? '') : ''
        rows.push(`${label},${step},${value ?? ''}${smoothed}`)
      }
    }
    download(rows.join('\n'), filename + '.csv', 'text/csv')
    return
  }
  const plotly = await loadPlotly()
  await plotly.downloadImage(
    {
      data: data.value,
      layout: { ...baseChartLayout(), showlegend: true },
    },
    { format, filename, width: 1200, height: 600 },
  )
}

defineExpose({ exportChart })
</script>

<style scoped>
@reference "@/assets/css/index.css";

.cell-chart {
  position: relative;
}
.chart {
  height: 220px;
}
.empty {
  @apply text-sm text-muted-color py-8 text-center;
}
</style>
