import { onBeforeUnmount, shallowRef, watch, type Ref } from 'vue'
import { loadPlotly } from '@/plotly/plotly'

const PLOTLY_CONFIG = { displayModeBar: false, responsive: true }

interface PlotPoint {
  data:
    | { type: 'bar'; marker: { color: string[] } }
    | { type: 'scatter'; name: string; line: { color: string } }
  pointNumber: number
  x: string | number
  y: number
  xaxis: { _offset: number; d2p: (x: string | number) => number }
  yaxis: { _offset: number; d2p: (y: number) => number }
  bbox: { x0: number; x1: number }
}

type PlotElement = HTMLElement & {
  on?: (event: string, handler: (event: { points: PlotPoint[] }) => void) => void
}

export function usePlotlyChart(
  container: Ref<HTMLElement | null>,
  data: () => Record<string, unknown>[],
  layout: () => Record<string, unknown>,
) {
  const hover = shallowRef<PlotPoint>()
  let plotted: PlotElement | null = null

  async function render() {
    hover.value = undefined
    const node: PlotElement | null = container.value
    if (plotted && plotted !== node) {
      const previous = plotted
      plotted = null
      void loadPlotly().then((Plotly) => Plotly.purge(previous))
    }
    if (!node) return
    const Plotly = await loadPlotly()
    if (container.value !== node) return
    if (plotted) {
      await Plotly.react(node, data(), layout(), PLOTLY_CONFIG)
    } else {
      await Plotly.newPlot(node, data(), layout(), PLOTLY_CONFIG)
      plotted = node
      node.on?.('plotly_hover', ({ points }) => (hover.value = points[0]))
      node.on?.('plotly_unhover', () => (hover.value = undefined))
      node.on?.('plotly_relayout', () => (hover.value = undefined))
    }
  }

  watch([container, data, layout], render, { immediate: true, deep: true })

  onBeforeUnmount(() => {
    const node = container.value
    if (node) void loadPlotly().then((Plotly) => Plotly.purge(node))
  })

  return hover
}
