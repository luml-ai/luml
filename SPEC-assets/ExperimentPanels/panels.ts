// Shapes of the panels drawn in product:PROP-005. Nothing like this exists in luml yet; the
// names are a suggestion for the spec, not a contract.
import type { DynamicMetricSeries } from '@/blocks/DynamicMetrics/DynamicMetrics.vue'

type PanelBase = {
  /** The logged key, e.g. `train/loss`. The part before the first `/` is the section. */
  name: string
  wide?: boolean
  pinned?: boolean
  hidden?: boolean
  /** Shows the ⋮ menu open. */
  menuOpen?: boolean
  /** `loading`: nothing to draw yet. `failed`: nothing could be read. As MetricBucketPlot in luml. */
  status?: 'loading' | 'failed'
}

/** `seconds[i]` is the time from the start of the run at which `y[i]` was logged. */
export type ChartSeries = DynamicMetricSeries & { seconds?: number[] }

export type ChartMetric = { name: string; series: ChartSeries[] }

export type ChartPanel = PanelBase & {
  kind: 'chart'
  series: ChartSeries[]
  /** Other metrics the person put on the same chart (product:PROP-005 B-35). */
  added?: ChartMetric[]
  logScale?: boolean
  /** Shows the "Add metric" list open. */
  addOpen?: boolean
  /** Steps per drawn point when the chart shows bucket averages (long runs), as in luml. */
  aggregationSteps?: number
  /** A failed read next to data that is still drawn, as in luml. */
  error?: string
  /** Always drawn over time: system metrics are sampled by time, not by step (product:PROP-005 B-42). */
  timeOnly?: boolean
}

export type XAxis = 'step' | 'time'

/** Set once in the toolbar, for every line chart (product:PROP-005 B-34). `smoothing` is 0..0.99. */
export type ChartSettings = { smoothing: number; xAxis: XAxis }

export const DEFAULT_CHART_SETTINGS: ChartSettings = { smoothing: 0, xAxis: 'step' }

/** One logged series of media: `frames[i]` is the image at `steps[i]` (unused for audio and video). */
export type MediaItem = {
  modelId: string
  label: string
  frames: string[]
  /** Index into `steps` of the last step this item was logged at; later steps show an empty tile (B-44). */
  lastStep?: number
}

export type MediaView = 'step' | 'grid' | 'compare'

export type MediaPanel = PanelBase & {
  kind: 'image' | 'audio' | 'video'
  steps: number[]
  /** Index into `steps`. */
  step: number
  view?: MediaView
  items: MediaItem[]
  /** Compare view: two to four picked items, each at its own step. */
  picked?: { item: number; step: number }[]
  /** Index into `items` whose preview is open (a click on an image or video tile). */
  previewItem?: number
}

/** `counts[i][b]` is the share (0..1) of values in bin `b` at `steps[i]`. */
export type DistributionRun = { modelId: string; counts: number[][] }

export type DistributionPanel = PanelBase & {
  kind: 'distribution'
  steps: number[]
  range: [number, number]
  runs: DistributionRun[]
  /** Index into `steps` whose histogram is open. */
  openStep?: number
  /**
   * Long runs (product:PROP-005 B-60): more logged steps than columns fit, so only every
   * n-th logged step is shown; zooming in shows the rest.
   */
  shownEvery?: number
  /**
   * product:PROP-005 B-53: the value axis is cut to the main mass. `share` (0..1) of the
   * values lie outside it, between `min` and `max`; `steps` are the indexes that have some.
   */
  outside?: { share: number; min: number; max: number; steps: number[] }
  /** Shows the whole range instead of the cut one (the main mass becomes a thin band). */
  fullRange?: boolean
  /** product:PROP-005 B-54: indexes into `steps` where NaN or infinite values were logged. */
  nanSteps?: number[]
}

export type Panel = ChartPanel | MediaPanel | DistributionPanel

/**
 * product:PROP-005 B-58, B-61, B-63: a logged checkpoint is a reference to a file the person's
 * code wrote, with the re-runs started from it. `missing`: the file is no longer there.
 */
export type Checkpoint = {
  step: number
  path: string
  size: string
  savedAt: string
  missing?: boolean
  reruns?: string[]
}

export type PanelSection = { kind: 'pinned' | 'prefix' | 'none'; title: string; panels: Panel[] }

// The two sections Flow adds itself are told apart by `kind` (and drawn differently), so a
// logged prefix called `pinned` or `no prefix` can't be mistaken for them.
export const PINNED_SECTION = 'Pinned'
export const NO_PREFIX_SECTION = 'No prefix'

function matches(panel: Panel, query: string): boolean {
  return panel.name.toLowerCase().includes(query.toLowerCase())
}

/** Pinned panels first, then one section per name prefix, in the order the keys were logged. */
export function panelSections(panels: Panel[], query = ''): PanelSection[] {
  const visible = panels.filter((panel) => !panel.hidden && matches(panel, query))
  const sections: PanelSection[] = []
  const pinned = visible.filter((panel) => panel.pinned)
  if (pinned.length) sections.push({ kind: 'pinned', title: PINNED_SECTION, panels: pinned })
  for (const panel of visible.filter((item) => !item.pinned)) {
    const index = panel.name.indexOf('/')
    const kind = index > 0 ? 'prefix' : 'none'
    const title = index > 0 ? panel.name.slice(0, index) : NO_PREFIX_SECTION
    const section = sections.find((item) => item.kind === kind && item.title === title)
    if (section) section.panels.push(panel)
    else sections.push({ kind, title, panels: [panel] })
  }
  return sections
}

/** Hidden panels a search still finds, so a hidden metric does not look like one never logged. */
export function hiddenMatches(panels: Panel[], query = ''): Panel[] {
  return query ? panels.filter((panel) => panel.hidden && matches(panel, query)) : []
}
