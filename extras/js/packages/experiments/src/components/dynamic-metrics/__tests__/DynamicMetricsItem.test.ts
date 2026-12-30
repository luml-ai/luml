import { afterEach, beforeEach, describe, expect, it, vi } from 'vitest'
import { mount, type VueWrapper } from '@vue/test-utils'
import { defineComponent, ref } from 'vue'
import { CircleAlert } from '@lucide/vue'
import PrimeVue from 'primevue/config'
import DynamicMetricsItem from '../DynamicMetricsItem.vue'
import DistributionPlot from '../DistributionPlot.vue'
import MetricBucketPlot from '../MetricBucketPlot.vue'
import type { PlotStatus } from '../dynamic-metrics.interface'
import { plotlyService } from '@/services/PlotlyService'
import { ThemeKey } from '@/lib/theme/ThemeProvider'
import { MetricBucketStore } from '@/metric-buckets/MetricBucketStore'
import { traceUid } from '@/lib/metric-charts/bucketTraces'
import { BucketCache } from '@/metric-buckets/BucketCache'
import type { BucketReadRequest } from '@/metric-buckets/planner'
import type { ModelInfo } from '@/interfaces/interfaces'
import { ISOLATED_MARKER_SIZE, type StepRange } from '@/lib/metric-charts/bucketTraces'
import { FakeBucketSource, points, type ExperimentPoints } from './helpers/fakeBucketSource'
import { createPlotlyMock, settle } from './helpers/plotlyMock'

const plotlyMock = vi.hoisted(() => ({ current: null as unknown }))

vi.mock('@/services/PlotlyService', () => ({
  plotlyService: { getPlotly: vi.fn(async () => plotlyMock.current), preload: vi.fn() },
}))

const ContentStub = defineComponent({
  props: {
    title: String,
    loading: Boolean,
    aggregationSteps: { type: Number, default: null },
    error: { type: String, default: null },
  },
  data: () => ({ scaled: false }),
  template: '<div><slot /><slot v-if="scaled" name="scaled" /></div>',
})

const MODELS: Record<string, ModelInfo> = {
  m1: { name: 'Model A', color: '#112233' },
  m2: { name: 'Model B', color: '#445566' },
}

let mock: ReturnType<typeof createPlotlyMock>
let mounted: VueWrapper[] = []
let resizeCallbacks: ResizeObserverCallback[] = []

class ControllableResizeObserver {
  constructor(callback: ResizeObserverCallback) {
    resizeCallbacks.push(callback)
  }
  observe() {}
  unobserve() {}
  disconnect() {}
}

function setWidth(width: number) {
  Object.defineProperty(HTMLElement.prototype, 'clientWidth', {
    configurable: true,
    get: () => width,
  })
}

beforeEach(() => {
  mock = createPlotlyMock()
  plotlyMock.current = mock.plotly
  resizeCallbacks = []
  vi.stubGlobal('ResizeObserver', ControllableResizeObserver)
  setWidth(0)
})

afterEach(() => {
  mounted.forEach((wrapper) => wrapper.unmount())
  mounted = []
  vi.unstubAllGlobals()
})

function recordRequests(store: MetricBucketStore): BucketReadRequest[] {
  const requests: BucketReadRequest[] = []
  const subscribe = store.subscribe.bind(store)
  vi.spyOn(store, 'subscribe').mockImplementation((listener) => {
    const subscription = subscribe(listener)
    return {
      get state() {
        return subscription.state
      },
      request(request: BucketReadRequest) {
        requests.push(request)
        subscription.request(request)
      },
      close: () => subscription.close(),
    }
  })
  return requests
}

interface Setup {
  data: Record<string, ExperimentPoints>
  metric?: string
  fullRange: StepRange
  modelIds?: string[]
  cache?: BucketCache
  theme?: ReturnType<typeof ref<string>>
  legacy?: string[]
}

async function mountChart(setup: Setup) {
  const source = new FakeBucketSource(setup.data)
  for (const modelId of setup.legacy ?? []) source.legacy.add(modelId)
  const store = new MetricBucketStore(source, { debounceMs: 0, cache: setup.cache })
  const requests = recordRequests(store)
  const theme = setup.theme ?? ref('light')
  const wrapper = mount(DynamicMetricsItem, {
    props: {
      store,
      metricName: setup.metric ?? 'loss',
      modelIds: setup.modelIds ?? Object.keys(setup.data),
      fullRange: setup.fullRange,
      modelsInfo: MODELS,
    },
    global: {
      provide: { [ThemeKey]: theme },
      stubs: { DynamicMetricsItemContent: ContentStub, ProgressSpinner: true },
      directives: { tooltip: {} },
    },
  })
  mounted.push(wrapper)
  await settle()
  const element = wrapper.get('[data-testid="metric-plot"]').element as HTMLElement
  return { wrapper, source, store, requests, element, theme }
}

type Trace = Record<string, unknown> & { uid: string; x: number[]; y: (number | null)[] }

function traces(element?: HTMLElement): Trace[] {
  return mock.lastCall(element).traces as Trace[]
}

function lineOf(modelId: string, element?: HTMLElement): Trace {
  const line = traces(element).find((trace) => trace.uid === traceUid(modelId, 'line'))
  if (!line) throw new Error(`No line for ${modelId}`)
  return line
}

function point(data: Trace, pointNumber: number, curveNumber = 0) {
  const axis = { _offset: 0, d2p: (value: number) => value }
  return {
    data,
    curveNumber,
    x: data.x[pointNumber],
    customdata: (data.customdata as unknown[])[pointNumber],
    xaxis: axis,
  }
}

function xRange(element?: HTMLElement): unknown {
  return (mock.lastCall(element).layout.xaxis as Record<string, unknown>).range
}

const LONG: Record<string, ExperimentPoints> = {
  m1: { loss: points(0, 9999, (step) => step % 10) },
}

describe('DynamicMetricsItem rendering', () => {
  it('shows only runs at the hovered step, with a colour dot on each row', async () => {
    const { element, wrapper } = await mountChart({
      data: {
        m1: { loss: points(1, 3, (step) => step) },
        m2: { loss: points(2, 3, (step) => step * 2) },
      },
      fullRange: { first: 1, last: 3 },
    })
    const first = lineOf('m1', element)
    const second = lineOf('m2', element)
    mock.fire(element, 'plotly_hover', { points: [point(second, 0, 1), point(first, 1)] })
    await wrapper.vm.$nextTick()
    const card = wrapper.get('[role="tooltip"]')
    expect(card.text().match(/step 2/g)).toHaveLength(1)
    expect(card.findAll('b').map((row) => row.text())).toEqual(['Model A: 2', 'Model B: 4'])
    expect(
      card.findAll('.dot').map((dot) => (dot.element as HTMLElement).style.backgroundColor),
    ).toEqual(['rgb(17, 34, 51)', 'rgb(68, 85, 102)'])
    expect(card.get('p').find('.dot').exists()).toBe(false)

    // Plotly can include a neighbouring point of a sparse run.
    mock.fire(element, 'plotly_hover', { points: [point(first, 0), point(second, 0, 1)] })
    await wrapper.vm.$nextTick()
    expect(card.get('p').text()).toBe('step 1')
    expect(card.get('p').find('.dot').exists()).toBe(true)
    expect(card.findAll('.dot')).toHaveLength(1)
    expect(card.findAll('b').map((row) => row.text())).toEqual(['Model A: 1'])
    mock.fire(element, 'plotly_unhover')
    await wrapper.vm.$nextTick()
    expect(wrapper.find('[role="tooltip"]').exists()).toBe(false)
  })

  it('draws aggregated buckets as an average line over a min-max band in the model colour', async () => {
    const { element, wrapper } = await mountChart({
      data: LONG,
      fullRange: { first: 0, last: 9999 },
    })

    const drawn = traces(element)
    expect(drawn.map((trace) => trace.uid)).toEqual(['m1-band', 'm1-line'])
    const [band, line] = drawn as [Trace, Trace]
    // Level 4: 40 buckets of 256 steps, the last one holding steps 9984-9999; each spans its steps.
    const extents = Array.from({ length: 40 }, (_, index) => [
      index * 256,
      Math.min(index * 256 + 255, 9999),
    ])
    expect(band.x).toEqual([...extents.flat(), ...extents.flat().reverse()])
    expect(band.y).toEqual([...Array(80).fill(9), ...Array(80).fill(0)])
    expect(band.fill).toBe('toself')
    expect(band.fillcolor).toBe('rgba(17, 34, 51, 0.2)')
    expect(band.opacity).toBeUndefined()
    expect(band.hoverinfo).toBe('skip')
    expect((line.line as Record<string, unknown>).color).toBe('#112233')
    expect(line.y[0]).toBe((25 * 45 + 15) / 256)
    // Level 4 (256 steps per bucket) is the finest that fits 10,000 steps in 100 buckets.
    expect(line.x[0]).toBe(127.5)
    mock.fire(element, 'plotly_hover', { points: [point(line, 0)] })
    await wrapper.vm.$nextTick()
    const text = wrapper.get('[role="tooltip"]').text()
    expect(text).toContain('min 0 · max 9')
    expect(text).toContain('steps 0–255')
    expect(text).toContain('256 points')
    expect(wrapper.findComponent(ContentStub).props('aggregationSteps')).toBe(256)
  })

  it('draws a legacy experiment whose catalog has no count, min or max', async () => {
    const current = await mountChart({ data: LONG, fullRange: { first: 0, last: 9999 } })
    const expected = traces(current.element)
    const legacy = await mountChart({
      data: LONG,
      fullRange: { first: 0, last: 9999 },
      legacy: ['m1'],
    })

    const [catalog] = await legacy.source.getMetricCatalogs()
    expect(catalog).toMatchObject({
      ok: true,
      value: { revision: 2, metrics: [{ key: 'loss', count: null, min: null, max: null }] },
    })
    expect(traces(legacy.element)).toEqual(expected)
    expect(legacy.wrapper.findComponent(ContentStub).props('aggregationSteps')).toBe(256)
  })

  it('puts stable test hooks on the card: key, displayed level and state', async () => {
    const { wrapper } = await mountChart({ data: LONG, fullRange: { first: 0, last: 9999 } })
    const card = wrapper.findComponent(ContentStub)
    expect(card.attributes()).toMatchObject({
      'data-testid': 'metric-chart',
      'data-metric-key': 'loss',
      'data-level': '4',
      'data-state': 'final',
    })
  })

  it('draws exact logged values without a band at level 0', async () => {
    const { element, wrapper } = await mountChart({
      data: { m1: { loss: points(1, 3, (step) => [0, 0.1 + 0.2, 10, 0][step] ?? null) } },
      fullRange: { first: 1, last: 3 },
    })

    const drawn = traces(element)
    expect(drawn).toHaveLength(1)
    const line = lineOf('m1', element)
    expect(line.x).toEqual([1, 2, 3])
    expect(line.y).toEqual([0.1 + 0.2, 10, 0])
    expect(line.mode).toBe('lines')
    expect((line.line as Record<string, unknown>).shape).toBe('linear')
    mock.fire(element, 'plotly_hover', { points: [point(line, 0)] })
    await wrapper.vm.$nextTick()
    const card = wrapper.get('[role="tooltip"]')
    expect(card.get('p').text()).toBe('step 1')
    expect(card.get('b').text()).toBe('Model A: 0.30000000000000004')
    expect(wrapper.findComponent(ContentStub).props('aggregationSteps')).toBeNull()
  })

  it('draws a single point as a marker', async () => {
    const { element } = await mountChart({
      data: { m1: { loss: [{ step: 5, value: 2 }] } },
      fullRange: { first: 5, last: 5 },
    })

    expect(lineOf('m1', element).mode).toBe('lines+markers')
    expect(lineOf('m1', element).marker).toMatchObject({ size: [ISOLATED_MARKER_SIZE] })
    expect(xRange(element)).toEqual([4, 6])
  })

  it('draws nothing but does not fail when every value is NULL', async () => {
    const { element } = await mountChart({
      data: { m1: { loss: points(0, 9, () => null) } },
      fullRange: { first: 0, last: 9 },
    })

    expect(lineOf('m1', element).y.every((value) => value === null)).toBe(true)
    expect((mock.lastCall(element).layout.yaxis as Record<string, unknown>).range).toBeUndefined()
  })

  it('places sparse negative steps far from zero at their bucket midpoints', async () => {
    const { element } = await mountChart({
      data: { m1: { loss: points(-1_000_000, -999_000, () => 1, 7) } },
      fullRange: { first: -1_000_000, last: -999_006 },
    })

    const line = lineOf('m1', element)
    expect(line.x.every((x) => x >= -1_000_000 && x <= -999_006)).toBe(true)
    expect(xRange(element)).toEqual([-1_000_000, -999_006])
  })

  it('re-renders with Plotly.react when the theme changes', async () => {
    const theme = ref('light')
    const { element } = await mountChart({
      data: LONG,
      fullRange: { first: 0, last: 9999 },
      theme,
    })
    const before = mock.calls.length

    theme.value = 'dark'
    await settle()

    expect(mock.calls.length).toBeGreaterThan(before)
    expect(mock.lastCall(element).traces).toHaveLength(2)
    // The band is denser on a dark background and follows the theme of a drawn chart.
    expect(traces(element)[0]?.fillcolor).toBe('rgba(17, 34, 51, 0.35)')
    theme.value = 'light'
    await settle()
    expect(traces(element)[0]?.fillcolor).toBe('rgba(17, 34, 51, 0.2)')
    expect(mock.plotly.newPlot).not.toHaveBeenCalled()
  })
})

describe('DynamicMetricsItem zoom', () => {
  it('requests the zoomed range with the width-derived budget and keeps the zoom across updates', async () => {
    setWidth(800)
    const { element, requests, store, source } = await mountChart({
      data: LONG,
      fullRange: { first: 0, last: 9999 },
    })
    expect(requests.at(-1)).toEqual({
      modelIds: ['m1'],
      keys: ['loss'],
      startStep: 0,
      endStep: 9999,
      bucketBudget: 800,
    })

    mock.fire(element, 'plotly_relayout', { 'xaxis.range[0]': 100.4, 'xaxis.range[1]': 199.6 })
    await settle()

    expect(requests.at(-1)).toMatchObject({ startStep: 100, endStep: 200, bucketBudget: 800 })
    expect(xRange(element)).toEqual([100.4, 199.6])
    expect(mock.lastCall(element).layout.uirevision).toBe('loss')
    expect(lineOf('m1', element).x[0]).toBe(100)

    source.data.m1 = { loss: points(0, 10_999, (step) => step % 10) }
    await store.refreshCatalogs(['m1'])
    await settle()

    expect(xRange(element)).toEqual([100.4, 199.6])
  })

  it('shows the coarser data on screen while the finer level loads, then the finer data', async () => {
    const { element, source, wrapper } = await mountChart({
      data: LONG,
      fullRange: { first: 0, last: 9999 },
    })
    const coarse = lineOf('m1', element)
    source.hold()

    mock.fire(element, 'plotly_relayout', { 'xaxis.range': [1000, 1999] })
    await settle()

    const provisional = lineOf('m1', element)
    expect(provisional.x.length).toBeGreaterThan(0)
    // The level 4 buckets that overlap steps 1000-1999, already on screen.
    expect(provisional.x).toEqual(coarse.x.filter((x) => x >= 895.5 && x <= 1919.5))
    expect(provisional.x).toHaveLength(5)
    expect(wrapper.findComponent(ContentStub).props('loading')).toBe(true)

    source.releaseAll()
    await settle()

    const fine = lineOf('m1', element)
    // Level 2 (16 steps per bucket) is the finest that fits 1,000 steps in 100 buckets.
    expect(fine.x[0]).toBe((992 + 1007) / 2)
    expect(wrapper.findComponent(ContentStub).props('loading')).toBe(false)
    expect(wrapper.findComponent(ContentStub).props('aggregationSteps')).toBe(16)
  })

  it('applies only the latest zoom when the level changes while a request is in flight', async () => {
    const { element, source } = await mountChart({
      data: LONG,
      fullRange: { first: 0, last: 9999 },
    })
    source.hold()

    mock.fire(element, 'plotly_relayout', { 'xaxis.range': [1000, 1999] })
    await settle()
    mock.fire(element, 'plotly_relayout', { 'xaxis.range': [1000, 1049] })
    await settle()
    source.releaseAll()
    await settle()

    const line = lineOf('m1', element)
    expect(line.x[0]).toBe(1000)
    expect(line.x.length).toBe(50)
    expect(source.abortedCalls).toBe(1)
  })

  it('resets to the full range on double-click', async () => {
    const { element, requests } = await mountChart({
      data: LONG,
      fullRange: { first: 0, last: 9999 },
    })
    mock.fire(element, 'plotly_relayout', { 'xaxis.range': [1000, 1999] })
    await settle()

    mock.fire(element, 'plotly_doubleclick')
    await settle()

    expect(requests.at(-1)).toMatchObject({ startStep: 0, endStep: 9999 })
    expect(xRange(element)).toEqual([0, 9999])
    expect(mock.lastCall(element).config.doubleClick).toBe(false)
  })

  it('autoranges y to the visible buckets, band included', async () => {
    const { element } = await mountChart({
      data: { m1: { loss: points(0, 199, (step) => (step < 100 ? step : 1000)) } },
      fullRange: { first: 0, last: 199 },
    })
    mock.fire(element, 'plotly_relayout', { 'xaxis.range': [0, 49] })
    await settle()

    const yaxis = mock.lastCall(element).layout.yaxis as Record<string, unknown>
    expect(yaxis.fixedrange).toBe(true)
    expect(yaxis.range).toEqual([0 - 49 * 0.05, 49 + 49 * 0.05])
  })

  it('asks for a new budget when the chart is resized', async () => {
    setWidth(400)
    const { requests } = await mountChart({ data: LONG, fullRange: { first: 0, last: 9999 } })
    expect(requests.at(-1)?.bucketBudget).toBe(400)

    setWidth(1200)
    resizeCallbacks.forEach((callback) => callback([], {} as ResizeObserver))
    await new Promise((resolve) => setTimeout(resolve, 150))
    await settle()

    expect(requests.at(-1)?.bucketBudget).toBe(1200)
  })
})

describe('DynamicMetricsItem comparison', () => {
  it('requests every experiment at one level and keeps the short one visible', async () => {
    const { element, source } = await mountChart({
      data: {
        m1: { loss: points(0, 99_999, () => 1) },
        m2: { loss: points(0, 299, () => 2) },
      },
      fullRange: { first: 0, last: 99_999 },
    })

    const levels = new Set(source.bucketCalls.map((call) => call.level))
    expect(levels.size).toBe(1)
    expect(source.bucketCalls.map((call) => call.modelIds)).toEqual([['m1'], ['m2']])
    const short = lineOf('m2', element)
    expect(short.y.length).toBeGreaterThan(0)
    expect(short.y.every((value) => value === 2)).toBe(true)
    expect(Math.max(...short.x)).toBeLessThanOrEqual(299)
    expect((lineOf('m2', element).line as Record<string, unknown>).color).toBe('#445566')
  })

  it('draws no trace for an experiment without the metric', async () => {
    const { element } = await mountChart({
      data: { m1: { loss: points(0, 9) }, m2: { acc: points(0, 9) } },
      fullRange: { first: 0, last: 9 },
    })

    expect(traces(element).map((trace) => trace.uid)).toEqual(['m1-line'])
  })

  it('draws the healthy experiments next to one in error', async () => {
    const source = new FakeBucketSource({ m1: { loss: points(0, 9) }, m2: { loss: points(0, 9) } })
    source.catalogErrors.add('m2')
    const store = new MetricBucketStore(source, { debounceMs: 0 })
    const wrapper = mount(DynamicMetricsItem, {
      props: {
        store,
        metricName: 'loss',
        modelIds: ['m1', 'm2'],
        fullRange: { first: 0, last: 9 },
        modelsInfo: MODELS,
      },
      global: {
        provide: { [ThemeKey]: ref('light') },
        stubs: { DynamicMetricsItemContent: ContentStub, ProgressSpinner: true },
      },
    })
    mounted.push(wrapper)
    await settle()

    expect(traces().map((trace) => trace.uid)).toEqual(['m1-line'])
    expect(wrapper.text()).not.toContain('Data could not be loaded.')
  })

  it('keeps the series drawn and shows the error in the card when a re-fetch fails', async () => {
    const { wrapper, source, store } = await mountChart({
      data: { m1: { loss: points(0, 9) } },
      fullRange: { first: 0, last: 99 },
    })
    const before = lineOf('m1').x
    expect(before.length).toBeGreaterThan(0)
    expect(wrapper.findComponent(ContentStub).props('error')).toBeNull()

    source.data.m1 = { loss: points(0, 19) }
    source.bucketErrors.add('m1')
    await store.refreshCatalogs(['m1'])
    await settle()

    expect(lineOf('m1').x).toEqual(before)
    expect(wrapper.findComponent(ContentStub).props('error')).toBe(
      'Model A: The experiment could not be read.',
    )
    expect(wrapper.findComponent(ContentStub).attributes('data-state')).toBe('error')
    expect(wrapper.text()).not.toContain('Data could not be loaded.')
  })

  it('still draws whole series when the cache bound is too small to hold them', async () => {
    const { element, store } = await mountChart({
      data: LONG,
      fullRange: { first: 0, last: 9999 },
      cache: new BucketCache({ maxBuckets: 2 }),
    })

    expect(lineOf('m1', element).x).toHaveLength(40)
    expect(store.cache).toBeInstanceOf(BucketCache)
  })
})

describe('DynamicMetricsItem lifecycle', () => {
  it('aborts its read and draws nothing more when unmounted during a load', async () => {
    const source = new FakeBucketSource(LONG)
    source.hold()
    const store = new MetricBucketStore(source, { debounceMs: 0 })
    const wrapper = mount(DynamicMetricsItem, {
      props: {
        store,
        metricName: 'loss',
        modelIds: ['m1'],
        fullRange: { first: 0, last: 9999 },
        modelsInfo: MODELS,
      },
      global: {
        provide: { [ThemeKey]: ref('light') },
        stubs: { DynamicMetricsItemContent: ContentStub, ProgressSpinner: true },
      },
    })
    await settle()
    expect(source.bucketCalls).toHaveLength(1)

    wrapper.unmount()
    const rendersAfterUnmount = mock.calls.length
    source.releaseAll()
    await settle()

    expect(source.abortedCalls).toBe(1)
    expect(mock.calls.length).toBe(rendersAfterUnmount)
  })

  it('can leave the metrics tab while the chart library loads', async () => {
    const getPlotly = vi.mocked(plotlyService.getPlotly)
    const waiting: (() => void)[] = []
    getPlotly.mockImplementation(
      () => new Promise((resolve) => waiting.push(() => resolve(plotlyMock.current as never))),
    )
    try {
      const wrapper = mount(DynamicMetricsItem, {
        props: {
          store: new MetricBucketStore(new FakeBucketSource({ m1: { loss: points(0, 9) } }), {
            debounceMs: 0,
          }),
          metricName: 'loss',
          modelIds: ['m1'],
          fullRange: { first: 0, last: 9 },
          modelsInfo: MODELS,
        },
        global: {
          provide: { [ThemeKey]: ref('light') },
          stubs: { DynamicMetricsItemContent: ContentStub, ProgressSpinner: true },
        },
      })
      await settle()
      expect(waiting.length).toBeGreaterThan(0)

      wrapper.unmount()
      waiting.forEach((finish) => finish())
      await settle()

      expect(mock.calls).toHaveLength(0)
    } finally {
      getPlotly.mockImplementation(async () => plotlyMock.current as never)
    }
  })

  it('fills the fullscreen chart opened during a load from the same read', async () => {
    setWidth(800)
    const { wrapper, source } = await mountChart({
      data: LONG,
      fullRange: { first: 0, last: 9999 },
    })
    const inline = wrapper.get('[data-testid="metric-plot"]').element as HTMLElement
    source.hold()
    mock.fire(inline, 'plotly_relayout', { 'xaxis.range': [1000, 1999] })
    await settle()

    const content = wrapper.findComponent(ContentStub)
    ;(content.vm as unknown as { scaled: boolean }).scaled = true
    await settle()
    const plots = wrapper.findAll('[data-testid="metric-plot"]')
    expect(plots).toHaveLength(2)
    const scaled = plots[1]?.element as HTMLElement
    expect(lineOf('m1', scaled).x.length).toBeGreaterThan(0)

    source.releaseAll()
    await settle()

    expect(lineOf('m1', scaled).x.length).toBeGreaterThan(0)
    expect(lineOf('m1', inline).x[0]).toBe(1000 + 1.5)
  })
})

describe('DynamicMetricsItem fullscreen status', () => {
  async function openFullscreen() {
    setWidth(800)
    const chart = await mountChart({ data: LONG, fullRange: { first: 0, last: 9999 } })
    const content = chart.wrapper.findComponent(ContentStub)
    ;(content.vm as unknown as { scaled: boolean }).scaled = true
    await settle()
    const [inline, scaled] = chart.wrapper
      .findAll('[data-testid="metric-plot"]')
      .map((plot) => plot.element as HTMLElement)
    const scaledStatus = () => chart.wrapper.get('[data-testid="scaled-status"]')
    return { ...chart, content, inline: inline!, scaled: scaled!, scaledStatus }
  }

  it('shows a failed and a loading zoom of the fullscreen chart in the fullscreen view only', async () => {
    const { source, content, scaled, scaledStatus } = await openFullscreen()
    expect(scaledStatus().find('[data-testid="chart-error"]').exists()).toBe(false)

    source.hold()
    mock.fire(scaled, 'plotly_relayout', { 'xaxis.range': [1000, 1999] })
    await settle()
    expect(scaledStatus().findComponent({ name: 'ProgressSpinner' }).exists()).toBe(true)
    expect(content.props('loading')).toBe(false)

    source.bucketErrors.add('m1')
    source.releaseAll()
    await settle()
    expect(lineOf('m1', scaled).x.length).toBeGreaterThan(0)
    expect(scaledStatus().find('[data-testid="chart-error"]').exists()).toBe(true)
    expect(scaledStatus().findComponent({ name: 'ProgressSpinner' }).exists()).toBe(false)
    expect(content.props('error')).toBeNull()
  })

  it('keeps a failed zoom of the card chart out of the fullscreen view', async () => {
    const { source, content, inline, scaledStatus } = await openFullscreen()
    source.bucketErrors.add('m1')
    mock.fire(inline, 'plotly_relayout', { 'xaxis.range': [1000, 1999] })
    await settle()

    expect(content.props('error')).toBe('Model A: The experiment could not be read.')
    expect(scaledStatus().find('[data-testid="chart-error"]').exists()).toBe(false)
  })

  it('explains the aggregation of the fullscreen chart', async () => {
    const { scaledStatus } = await openFullscreen()
    expect(scaledStatus().findComponent(CircleAlert).exists()).toBe(true)
  })
})

describe('DynamicMetricsItem draw state', () => {
  function cardState(wrapper: VueWrapper): string | undefined {
    return wrapper.findComponent(ContentStub).attributes('data-state')
  }

  function emittedStates(wrapper: VueWrapper): string[] {
    const events = wrapper.findComponent(MetricBucketPlot).emitted('status') ?? []
    return events.map(([status]) => (status as PlotStatus).state)
  }

  /** Resolves every pending draw but the newest, which a newer draw superseded. */
  async function settleSupersededDraws(): Promise<void> {
    while (mock.pendingDraws.length > 1) mock.settleDraw()
    await settle()
  }

  it('reports final only after Plotly has drawn the data', async () => {
    mock.holdDraws()
    const { wrapper } = await mountChart({ data: LONG, fullRange: { first: 0, last: 9999 } })
    expect(mock.pendingDraws.length).toBeGreaterThan(0)
    expect(cardState(wrapper)).toBe('loading')

    mock.releaseDraws()
    await settle()

    expect(cardState(wrapper)).toBe('final')
  })

  it('reports no stale final when a newer request supersedes a pending draw', async () => {
    mock.holdDraws()
    const { wrapper, source } = await mountChart({
      data: LONG,
      fullRange: { first: 0, last: 9999 },
    })
    source.hold()
    await wrapper.setProps({ fullRange: { first: 0, last: 4999 } })
    await settle()

    await settleSupersededDraws()
    expect(cardState(wrapper)).toBe('loading')

    mock.settleDraw()
    await settle()
    // The newest draw shows the first answer while the newer request loads.
    expect(cardState(wrapper)).toBe('provisional')
    expect(emittedStates(wrapper)).not.toContain('final')

    mock.releaseDraws()
    source.releaseAll()
    await settle()
    expect(cardState(wrapper)).toBe('final')
  })

  it('ends in the error state when Plotly fails to draw', async () => {
    mock.holdDraws()
    const { wrapper } = await mountChart({ data: LONG, fullRange: { first: 0, last: 9999 } })
    await settleSupersededDraws()

    mock.settleDraw(new Error('WebGL lost'))
    await settle()

    expect(cardState(wrapper)).toBe('error')
    expect(wrapper.findComponent(ContentStub).props('error')).toBe('Data could not be loaded.')
    expect(emittedStates(wrapper)).not.toContain('final')
  })

  it('ends in the error state when Plotly fails to load', async () => {
    const getPlotly = vi.mocked(plotlyService.getPlotly)
    getPlotly.mockRejectedValue(new Error('chunk failed'))
    try {
      const { wrapper } = await mountChart({
        data: { m1: { loss: points(0, 9) } },
        fullRange: { first: 0, last: 9 },
      })
      expect(cardState(wrapper)).toBe('error')
    } finally {
      getPlotly.mockImplementation(async () => plotlyMock.current as never)
    }
  })
})

describe('line chart axes and overlays', () => {
  it('marks available checkpoints on steps and keeps copied history aligned across zoom and time', async () => {
    const loss = points(0, 999).map((p) => ({ ...p, loggedMs: 1000 + p.step * 30000 }))
    const { wrapper, element } = await mountChart({
      data: { m1: { loss } },
      fullRange: { first: 0, last: 999 },
    })
    const rerun = {
      id: 'm0',
      name: 'first',
      step: 750,
      time_shift_ms: 0,
      copied_ms: { loss: 22500000 },
    }
    const checkpoint = { path: 'file.pt', step: 1050, format: null, size: null, logged_ms: null }
    const catalog = {
      rerun,
      checkpoints: [checkpoint, { ...checkpoint, step: 800, exists: false }],
    }
    await wrapper.setProps({ catalog })
    await settle()
    const layout = () => mock.lastCall(element).layout
    expect(layout().shapes).toMatchObject([
      { type: 'rect', x0: 0, x1: 750, opacity: 0.04 },
      { type: 'line', x0: 750 },
      { type: 'line', x0: 1050 },
    ])
    expect(layout().annotations).toMatchObject([
      { x: 750, hovertext: expect.stringContaining('Steps up to 750 are copied from first.') },
      { x: 1050, hovertext: 'Checkpoint at step 1,050' },
    ])
    expect(lineOf('m1', element).customdata).toContainEqual(
      expect.objectContaining({
        details: expect.stringContaining('Re-run started from the checkpoint at step 750'),
      }),
    )
    await wrapper.getComponent(MetricBucketPlot).vm.exportChart('svg')
    expect(mock.plotly.downloadImage.mock.calls[0]?.[0].layout.shapes).toEqual(layout().shapes)
    await wrapper.setProps({ byTime: true })
    await settle()
    expect(layout().annotations).toMatchObject([{ x: 375 }])
    mock.fire(element, 'plotly_relayout', { 'xaxis.range': [50, 250] })
    await settle()
    expect(layout().shapes).toMatchObject([{ type: 'rect', x0: 50, x1: 250 }])
    mock.fire(element, 'plotly_relayout', { 'xaxis.range': [410, 450] })
    await settle()
    expect(layout().shapes).toEqual([])
    await wrapper.setProps({ byTime: false, catalog: { rerun: { ...rerun, time_shift_ms: null } } })
    await settle()
    expect(layout().shapes).toEqual([])
    await wrapper.setProps({ catalog: { rerun: { ...rerun, step: -1 } } })
    await settle()
    expect(layout().shapes).toEqual([])
    await wrapper.setProps({ catalog, modelIds: ['m1', 'm2'] })
    await settle()
    expect(layout().shapes).toEqual([])
  })

  it('uses elapsed minutes per run and refines a time zoom by the underlying steps', async () => {
    const data = {
      m1: { loss: points(0, 999).map((p) => ({ ...p, loggedMs: 1000 + p.step * 60000 })) },
      m2: { loss: points(0, 999).map((p) => ({ ...p, loggedMs: 1000 + p.step * 120000 })) },
    }
    const { wrapper, element, requests, source } = await mountChart({
      data,
      fullRange: { first: 0, last: 999 },
    })
    await wrapper.setProps({ byTime: true })
    await settle()
    expect(source.bucketCalls.at(-1)?.include_time).toBe(true)
    expect(lineOf('m1', element).x[0]).toBe(7.5)
    expect(lineOf('m2', element).x[0]).toBe(15)
    expect(xRange(element)).toEqual([0, 1998])
    mock.fire(element, 'plotly_hover', { points: [point(lineOf('m1', element), 0)] })
    await wrapper.vm.$nextTick()
    expect(wrapper.get('[role="tooltip"] p').text()).toBe('steps 0–15 · 7.5m')
    mock.fire(element, 'plotly_relayout', { 'xaxis.range': [60, 64] })
    await settle()
    expect(wrapper.find('[role="tooltip"]').exists()).toBe(false)
    expect(requests.at(-1)).toMatchObject({ startStep: 16, endStep: 79 })
    expect(lineOf('m1', element).x).toContain(61)
    expect(lineOf('m2', element).x).toContain(62)
    await wrapper.setProps({ byTime: false })
    await settle()
    expect(xRange(element)).toEqual([0, 999])
    expect(lineOf('m1', element).x).toEqual(lineOf('m2', element).x)
  })

  it('reads the steps of the whole new range when a time zoom is panned', async () => {
    const data = {
      m1: { loss: points(0, 999).map((p) => ({ ...p, loggedMs: 1000 + p.step * 60000 })) },
    }
    const { wrapper, element, requests } = await mountChart({
      data,
      fullRange: { first: 0, last: 999 },
    })
    await wrapper.setProps({ byTime: true })
    await settle()
    mock.fire(element, 'plotly_relayout', { 'xaxis.range': [100, 200] })
    await settle()
    expect(Math.max(...lineOf('m1', element).x)).toBeLessThanOrEqual(215)
    mock.fire(element, 'plotly_relayout', { 'xaxis.range': [150, 250] })
    await settle()
    const request = requests.at(-1)!
    expect(request.startStep).toBeLessThanOrEqual(150)
    expect(request.endStep).toBeGreaterThanOrEqual(250)
    const x = lineOf('m1', element).x
    expect(x.some((minute) => minute > 230)).toBe(true)
  })

  it('keeps system data on time and leaves gaps in partially timed series', async () => {
    const { element } = await mountChart({
      data: {
        m1: {
          'system/cpu': [
            { step: 0, value: 4, loggedMs: 1000 },
            { step: 1, value: 2 },
            { step: 2, value: 1, loggedMs: 61000 },
          ],
        },
      },
      metric: 'system/cpu',
      fullRange: { first: 0, last: 2 },
    })
    expect(lineOf('m1', element).x).toEqual([0, null, 1])
    expect(lineOf('m1', element).y).toEqual([4, null, 1])
  })

  it('aligns system samples with training points by time when added to a step chart', async () => {
    const { wrapper, element } = await mountChart({
      data: {
        m1: {
          loss: [
            { step: 0, value: 2, loggedMs: 1000 },
            { step: 50, value: 1, loggedMs: 31000 },
          ],
          'system/gpu_utilization': [
            { step: 0, value: 30, loggedMs: 1000 },
            { step: 1, value: 95, loggedMs: 11000 },
          ],
        },
      },
      fullRange: { first: 0, last: 50 },
    })
    await wrapper.setProps({ added: ['system/gpu_utilization'] })
    await settle()
    expect(traces(element).map((line) => line.x)).toEqual([
      [0, 0.5],
      [0, 1 / 6],
    ])
    await wrapper.setProps({ added: [] })
    await settle()
    expect(lineOf('m1', element).x).toEqual([0, 50])
  })

  it('uses color per experiment, dash per metric, and draws only available series', async () => {
    const { wrapper, element } = await mountChart({
      data: { m1: { loss: points(0, 2), val: points(0, 2) }, m2: { loss: points(1, 2) } },
      fullRange: { first: 0, last: 2 },
    })
    await wrapper.setProps({ added: ['val'] })
    await settle()
    const lines = traces(element)
    expect(new Set(lines.map((t) => t.uid)).size).toBe(3)
    expect(lines.map((t) => t.name)).toEqual(['Model A · loss', 'Model A · val', 'Model B · loss'])
    expect(lines[0]?.line).toMatchObject({ color: '#112233' })
    expect(lines[1]?.line).toMatchObject({ color: '#112233', dash: '6 4' })
    expect(lines[2]?.line).toMatchObject({ color: '#445566' })
    expect(wrapper.findAll('.legend li').map((el) => el.text())).toEqual([
      'Model A',
      'Model B',
      'loss',
      'val',
    ])
  })

  it('draws faint raw values and resets smoothing across gaps and nonpositive log values', async () => {
    const { wrapper, element } = await mountChart({
      data: { m1: { loss: points(0, 5, (i) => [4, 10, null, 0, 1, 100][i]!) } },
      fullRange: { first: 0, last: 5 },
    })
    await wrapper.setProps({ smoothing: 0.5, logScale: true })
    await settle()
    expect(traces(element)[0]).toMatchObject({ y: [4, 10, null, null, 1, 100], opacity: 0.3 })
    expect(lineOf('m1', element).y).toEqual([4, 7, null, null, 1, 50.5])
    expect(mock.lastCall(element).layout.yaxis).toMatchObject({ type: 'log', range: [-0.1, 2.1] })
    mock.fire(element, 'plotly_hover', { points: [point(lineOf('m1', element), 1)] })
    await wrapper.vm.$nextTick()
    const card = wrapper.get('[role="tooltip"]')
    expect(card.get('b').text()).toBe('Model A: 7')
    expect(card.text()).toContain('raw 10')
  })
})

it('marks the last copied heatmap column, including on export, only while in view', async () => {
  const points = [0, 100, 400, 751, 752].map((step) => ({
    step,
    min: 0,
    max: 1,
    counts: [1],
    nan_count: 0,
    inf_count: 0,
    logged_ms: null,
  }))
  const rerun = { id: 'm0', name: 'first', step: 750, time_shift_ms: 1000 }
  const wrapper = mount(DistributionPlot, {
    props: { runs: [{ name: 'second', color: '#123456', points }], rerun },
    global: { provide: { [ThemeKey]: ref('light') }, stubs: { Button: true } },
  })
  mounted.push(wrapper)
  await settle()
  const element = wrapper.get('.heatmap').element as HTMLElement
  expect(mock.lastCall(element).layout.annotations).toMatchObject([{ x: 2.5 }])
  await wrapper.vm.exportImage('png', 'weights', 'weights')
  expect(mock.plotly.downloadImage.mock.calls[0]?.[0].layout.annotations).toMatchObject([
    { x: 2.5 },
  ])
  mock.fire(element, 'plotly_relayout', { 'xaxis.range': [1, 4] })
  await settle()
  expect(mock.lastCall(element).layout.annotations).toMatchObject([{ x: 1.5 }])
  mock.fire(element, 'plotly_relayout', { 'xaxis.range': [2, 3] })
  await settle()
  expect(mock.lastCall(element).layout.annotations).toEqual([])
})

it('gives each experiment of a comparison its own value axis and color scale on request', async () => {
  const base = { nan_count: 0, inf_count: 0, logged_ms: null }
  const wide = [0, 1].map((step) => ({ ...base, step, min: -2, max: 2, counts: [1, 1, 1, 1] }))
  const narrow = [0, 1].map((step) => ({ ...base, step, min: 0.3, max: 0.4, counts: [3, 1] }))
  const wrapper = mount(DistributionPlot, {
    props: {
      runs: [
        { name: 'wide', color: '#111111', points: wide },
        { name: 'narrow', color: '#222222', points: narrow },
      ],
    },
    global: {
      plugins: [[PrimeVue, { unstyled: true }]],
      provide: { [ThemeKey]: ref('light') },
      stubs: { Button: true },
    },
  })
  mounted.push(wrapper)
  await settle()
  const element = wrapper.get('.heatmap').element as HTMLElement
  const drawn = () => {
    const { layout, traces: data } = mock.lastCall(element)
    const maps = (data as { type: string; zmax: number; z: number[][] }[]).filter(
      (trace) => trace.type === 'heatmap',
    )
    const rows = maps.map((map) => map.z.filter((row) => row[0]! > 0).length)
    return { axes: [layout.yaxis.ticktext, layout.yaxis2.ticktext], maps, rows }
  }

  // One axis for both: the narrow experiment takes a couple of the 64 rows.
  const shared = drawn()
  expect(shared.axes[0]).toEqual(['-2', '0', '2'])
  expect(shared.axes[1]).toEqual(shared.axes[0])
  expect(shared.maps[0]!.zmax).toBe(shared.maps[1]!.zmax)
  expect(shared.rows[1]).toBeLessThanOrEqual(3)
  expect(wrapper.find('.peak').exists()).toBe(false)

  const buttons = wrapper.findAll('.axes [role="radio"], .axes button')
  await buttons.find((button) => button.text() === 'Own')!.trigger('click')
  await settle()

  const own = drawn()
  expect(own.axes[0]).toEqual(['-2', '0', '2'])
  expect(own.axes[1]).toEqual(['0.3', '0.35', '0.4'])
  expect(own.rows[1]).toBe(64)
  expect(own.maps[0]!.zmax).toBeLessThan(own.maps[1]!.zmax)
  expect(wrapper.findAll('.peak')).toHaveLength(2)
  expect(wrapper.get('.axes').text()).toContain('its own range and color scale')
  // The panel that holds the chart keeps the choice.
  expect(wrapper.emitted('update:own')).toEqual([[true]])

  // A step's histogram still draws both experiments on the one common axis.
  mock.fire(element, 'plotly_click', { points: [{ data: { meta: 1 }, pointNumber: [0, 0] }] })
  await settle()
  const bars = mock.lastCall(wrapper.get('.histogram').element as HTMLElement)
  expect(bars.layout.xaxis.ticktext).toEqual(['-2', '0', '2'])
  expect(bars.traces).toHaveLength(2)
})

it('zooms the value axis of a heatmap to the dragged range and back', async () => {
  const base = { nan_count: 0, inf_count: 0, logged_ms: null }
  const run = (name: string) => ({
    name,
    color: '#111111',
    points: [0, 1].map((step) => ({ ...base, step, min: -2, max: 2, counts: [1, 1, 1, 1] })),
  })
  const wrapper = mount(DistributionPlot, {
    props: { runs: [run('a'), run('b')] },
    global: {
      plugins: [[PrimeVue, { unstyled: true }]],
      provide: { [ThemeKey]: ref('light') },
      stubs: { Button: { props: ['label'], template: '<button>{{ label }}</button>' } },
    },
  })
  mounted.push(wrapper)
  await settle()
  const element = wrapper.get('.heatmap').element as HTMLElement
  const ticks = () => {
    const layout = mock.lastCall(element).layout as Record<string, { ticktext: string[] }>
    return [layout.yaxis!.ticktext, layout.yaxis2!.ticktext]
  }
  expect(wrapper.text()).toContain('Drag to zoom in')

  // Rows 32 to 48 of 64 are the values from 0 to 1. On a shared axis both charts follow.
  mock.fire(element, 'plotly_relayout', { 'yaxis2.range[0]': 48, 'yaxis2.range[1]': 32 })
  await settle()
  expect(ticks()).toEqual([
    ['0', '0.5', '1'],
    ['0', '0.5', '1'],
  ])
  expect(wrapper.text()).toContain('Zoomed in on values from 0 to 1.')
  expect(wrapper.text()).not.toContain('Drag to zoom in')
  // A quarter of the values of each step lies in each quarter of the range.
  const map = mock.lastCall(element).traces.find((trace) => trace.type === 'heatmap') as {
    z: number[][]
  }
  expect(map.z.reduce((sum, row) => sum + row[0]!, 0)).toBeCloseTo(0.25, 8)

  await wrapper
    .findAll('button')
    .find((button) => button.text() === 'Reset zoom')!
    .trigger('click')
  await settle()
  expect(ticks()[0]).toEqual(['-2', '0', '2'])

  // With an axis each, only the dragged chart zooms.
  await wrapper
    .findAll('.axes button')
    .find((button) => button.text() === 'Own')!
    .trigger('click')
  await settle()
  mock.fire(element, 'plotly_relayout', { 'yaxis2.range': [0, 32] })
  await settle()
  expect(ticks()).toEqual([
    ['-2', '0', '2'],
    ['-2', '-1', '0'],
  ])
  mock.fire(element, 'plotly_doubleclick')
  await settle()
  expect(ticks()[1]).toEqual(['-2', '0', '2'])
  expect(wrapper.text()).not.toContain('Reset zoom')
})
