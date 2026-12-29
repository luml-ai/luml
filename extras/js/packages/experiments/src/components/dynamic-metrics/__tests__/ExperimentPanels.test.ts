import { afterEach, beforeEach, describe, expect, it, vi } from 'vitest'
import { mount, type VueWrapper } from '@vue/test-utils'
import { createPinia, setActivePinia } from 'pinia'
import { defineComponent, markRaw, ref } from 'vue'
import { automatic, type PanelSource, type LayoutCopy } from '@/panels/layout'
import { openView, saveView } from '@/panels/storage'
import { makeLayoutLink, readLayoutLink } from '@/panels/link'
import { MetricBucketStore } from '@/metric-buckets/MetricBucketStore'
import { useEvalsStore } from '@/store/evals'
import { useDynamicMetricsStore } from '@/store/dynamic-metrics'
import { plotlyService } from '@/services/PlotlyService'
import { FakeBucketSource, points, type ExperimentPoints } from './helpers/fakeBucketSource'
import { createPlotlyMock, installIntersectionObserver, settle } from './helpers/plotlyMock'

vi.mock('@luml/lui', async (importOriginal) => ({
  ...(await importOriginal<typeof import('@luml/lui')>()),
  useToast: () => ({ add: notify }),
}))

const download = vi.hoisted(() => vi.fn())
vi.mock('@/helpers/files', async (importOriginal) => ({
  ...(await importOriginal<typeof import('@/helpers/files')>()),
  downloadFileFromBlob: download,
}))

const notify = vi.hoisted(() => vi.fn())
const plotlyMock = vi.hoisted(() => ({ current: null as unknown }))

vi.mock('@/services/PlotlyService', () => ({
  plotlyService: { getPlotly: vi.fn(async () => plotlyMock.current), preload: vi.fn() },
}))

const DynamicMetricsItem = { name: 'DynamicMetricsItem' }
const ContentStub = defineComponent({
  props: { title: String, loading: Boolean, aggregationSteps: { type: Number, default: null } },
  template: '<div><slot name="actions" /><slot /></div>',
})

let mock: ReturnType<typeof createPlotlyMock>
let viewport: ReturnType<typeof installIntersectionObserver>
let wrapper: VueWrapper | null = null
let theme = ref('light')

beforeEach(() => {
  setActivePinia(createPinia())
  vi.stubGlobal('matchMedia', () => ({
    matches: false,
    addEventListener: vi.fn(),
    removeEventListener: vi.fn(),
  }))
  mock = createPlotlyMock()
  plotlyMock.current = mock.plotly
  viewport = installIntersectionObserver()
  theme = ref('light')
  vi.stubGlobal(
    'ResizeObserver',
    class {
      observe() {}
      unobserve() {}
      disconnect() {}
    },
  )
})

afterEach(() => {
  wrapper?.unmount()
  wrapper = null
  localStorage.clear()
  sessionStorage.clear()
  history.replaceState(null, '', '/')
  vi.unstubAllGlobals()
})

function metrics(count: number): ExperimentPoints {
  return Object.fromEntries(
    Array.from({ length: count }, (_, index) => [`metric_${index}`, points(0, 99)]),
  )
}

async function mountMetrics(
  data: Record<string, ExperimentPoints>,
  prepare: (source: FakeBucketSource) => void = () => {},
  panelSource?: PanelSource,
) {
  const { default: ExperimentPanels } = await import('../ExperimentPanels.vue')
  const { ThemeKey } = await import('@/lib/theme/ThemeProvider')
  const source = new FakeBucketSource({ ...data })
  prepare(source)
  const evalsStore = useEvalsStore()
  evalsStore.metricBucketStore = markRaw(new MetricBucketStore(source, { debounceMs: 0 }))
  wrapper = mount(ExperimentPanels, {
    props: {
      panelSource,
      modelsInfo: Object.fromEntries(
        Object.keys(data).map((id) => [id, { name: id, color: '#111111' }]),
      ),
    },
    global: {
      directives: { tooltip: {} },
      provide: { [ThemeKey]: theme },
      stubs: {
        DynamicMetricsItemContent: ContentStub,
        LuiProgressSpinner: true,
        teleport: { template: '<div><slot /></div>' },
        LuiDialog: { template: '<div><slot /><slot name="footer" /></div>' },
      },
    },
  })
  await settle()
  return { wrapper, source, store: useDynamicMetricsStore() }
}

function plots(view: VueWrapper): Element[] {
  return view.findAll('[data-testid="metric-plot"]').map((plot) => plot.element)
}

function chartNames(view: VueWrapper): string[] {
  return view.findAllComponents(DynamicMetricsItem).map((item) => item.props('metricName'))
}

describe('ExperimentPanels lazy charts', () => {
  it('adds the next 50 or fewer per section, reusing cached data after folding', async () => {
    const { wrapper: view, source } = await mountMetrics({ m1: metrics(60) })
    expect(plots(view)).toHaveLength(50)
    expect(source.bucketCalls).toHaveLength(0)
    expect(mock.calls).toHaveLength(0)

    plots(view)
      .slice(0, 6)
      .forEach((plot) => viewport.setVisible(plot, true))
    await settle()
    // The six charts that came into view together share one read.
    expect(source.bucketCalls.map((call) => call.keys)).toEqual([
      ['metric_0', 'metric_1', 'metric_2', 'metric_3', 'metric_4', 'metric_5'],
    ])

    expect(view.get('.show-more').text()).toBe('Show 10 more · 10 left')
    await view.get('.show-more').trigger('click')
    await settle()
    expect(plots(view)).toHaveLength(60)
    viewport.setVisible(plots(view)[50] as Element, true)
    await settle()
    expect(source.bucketCalls).toHaveLength(2)

    await view.get('.section-header').trigger('click')
    expect(plots(view)).toHaveLength(0)
    await view.get('.section-header').trigger('click')
    await settle()
    plots(view)
      .slice(0, 6)
      .forEach((plot) => viewport.setVisible(plot, true))
    await settle()
    expect(source.bucketCalls).toHaveLength(2)
    expect(mock.lastCall(plots(view)[5] as HTMLElement).traces.length).toBeGreaterThan(0)
  })

  it('redraws only the charts that were drawn when the theme changes', async () => {
    const { wrapper: view } = await mountMetrics({ m1: metrics(10) })
    plots(view)
      .slice(0, 4)
      .forEach((plot) => viewport.setVisible(plot, true))
    await settle()
    const drawnBefore = new Set(mock.calls.map((call) => call.element))
    expect(drawnBefore.size).toBe(4)

    theme.value = 'dark'
    await settle()

    expect(new Set(mock.calls.map((call) => call.element))).toEqual(drawnBefore)
  })

  it('closes the subscription of a chart scrolled out of view', async () => {
    const { wrapper: view, source } = await mountMetrics({ m1: metrics(2) })
    source.hold()
    const [first] = plots(view) as [Element]
    viewport.setVisible(first, true)
    await settle()
    viewport.setVisible(first, false)
    await settle()
    source.releaseAll()
    await settle()

    expect(source.abortedCalls).toBe(1)
  })

  it('survives rapid filter changes', async () => {
    const { wrapper: view, source } = await mountMetrics({ m1: metrics(160) })
    source.hold()
    for (const key of [5, 6, 8, 7, 5]) {
      await view.get('input').setValue('metric_' + key)
      await settle()
      plots(view)
        .slice(0, 2)
        .forEach((plot) => viewport.setVisible(plot, true))
      await settle()
    }
    source.releaseAll()
    await settle()

    expect(chartNames(view)[0]).toBe('metric_5')
    // Every filter change aborted the one read its two charts shared; the last one is drawn.
    expect(source.abortedCalls).toBe(4)
    const [first] = plots(view) as [HTMLElement]
    expect(mock.lastCall(first).traces.length).toBeGreaterThan(0)
  })
})

describe('ExperimentPanels Plotly preload', () => {
  it('starts loading Plotly once when mounted, before any chart is in view', async () => {
    vi.mocked(plotlyService.preload).mockClear()
    vi.mocked(plotlyService.getPlotly).mockClear()
    await mountMetrics({ m1: metrics(3) })

    expect(plotlyService.preload).toHaveBeenCalledOnce()
    expect(plotlyService.getPlotly).not.toHaveBeenCalled()
  })
})

describe('ExperimentPanels names', () => {
  it('lists a key shared by several experiments once', async () => {
    const { wrapper: view } = await mountMetrics({
      m1: { loss: points(0, 9), acc: points(0, 9) },
      m2: { loss: points(0, 99) },
    })

    expect(chartNames(view)).toEqual(['loss', 'acc'])
    const loss = view.findAllComponents(DynamicMetricsItem)[0]
    expect(loss?.props('fullRange')).toEqual({ first: 0, last: 99 })
    expect(loss?.props('modelIds')).toEqual(['m1', 'm2'])
  })

  it('filters names case-insensitively before paging', async () => {
    const data = metrics(120)
    data['Train/LOSS'] = points(0, 9)
    const { wrapper: view } = await mountMetrics({ m1: data })
    await view.get('.show-more').trigger('click')
    expect(plots(view)).toHaveLength(101)
    await settle()

    await view.get('input').setValue('loss')
    await settle()

    expect(chartNames(view)).toEqual(['Train/LOSS'])
    expect(view.get('input').attributes('placeholder')).toBe('Search panels')

    await view.get('input').setValue('nothing-like-this')
    await settle()
    expect(chartNames(view)).toEqual([])
    expect(view.text()).toContain('No panels match the search.')
  })

  it('reports an experiment whose catalog failed in its status, as it is not charted', async () => {
    const { store } = await mountMetrics({ m1: metrics(1), m2: metrics(1) }, (source) =>
      source.catalogErrors.add('m2'),
    )
    expect(store.modelIds).toEqual(['m1'])
    expect(store.statuses.map((status) => [status.modelId, status.error?.code ?? null])).toEqual([
      ['m1', null],
      ['m2', 'needs-newer-reader'],
    ])
  })

  it('shows nothing for an empty catalog', async () => {
    const { wrapper: view } = await mountMetrics({ m1: {} })
    expect(view.findAllComponents(DynamicMetricsItem)).toHaveLength(0)
    expect(view.find('input').exists()).toBe(false)
  })
})

describe('ExperimentPanels refresh', () => {
  it('re-reads the catalog of the experiment and redraws the grown metric', async () => {
    const { wrapper: view, source, store } = await mountMetrics({ m1: { loss: points(0, 9) } })
    const [plot] = plots(view) as [HTMLElement]
    viewport.setVisible(plot, true)
    await settle()
    expect(mock.lastCall(plot).traces[0]?.x).toHaveLength(10)

    source.data.m1 = { loss: points(0, 19) }
    await store.refresh(['m1'])
    await settle()

    expect(source.getMetricCatalogs).toHaveBeenLastCalledWith(
      { modelIds: ['m1'], refresh: true },
      expect.any(AbortSignal),
      { timeoutMs: 30_000 },
    )
    expect(view.findComponent(DynamicMetricsItem).props('fullRange')).toEqual({
      first: 0,
      last: 19,
    })
    expect(mock.lastCall(plot).traces[0]?.x).toHaveLength(20)
  })
})

const sample = { m1: { 'train/loss': points(0, 5), 'val/loss': points(1, 3), lr: points(0, 1) } }
const artifact = { kind: 'artifact', id: 'm1', name: 'Run' } as const
const artifactKey = 'luml.experiments.view.artifact.m1'
const initial = { ...automatic, pinned: ['train/loss', 'not-here'], wide: ['lr'] }
const copy: LayoutCopy = { layout: null, group_id: 'g', group_name: 'tts', group_layout: initial }
function titles(view: VueWrapper) {
  return view.findAll('.section-title').map((title) => title.text())
}

async function click(view: VueWrapper, label: string) {
  const button = view.findAll('button, [role="menuitem"]').find((node) => node.text() === label)
  if (!button) throw new Error(`Missing ${label} in ${view.text()}`)
  await button.trigger('click')
  await settle()
}

async function action(view: VueWrapper, label: string, index = 0) {
  await view.findAll('[aria-label="Panel menu"]')[index]!.trigger('click')
  await click(view, label)
}

describe('panel layouts', () => {
  it('always offers the layout menu on an uploaded experiment and enables its actions after a change', async () => {
    localStorage.removeItem(artifactKey)
    const { wrapper: view } = await mountMetrics(sample, undefined, artifact)
    const item = (label: string) =>
      view.findAll('[role="menuitem"]').find((node) => node.text() === label)!
    await click(view, 'Layout')
    expect(view.text()).toContain(
      'This is the uploaded layout. Changes you make are kept in this browser only.',
    )
    expect(item('Show automatic order').attributes('aria-disabled')).toBe('true')
    expect(item('Reset layout').attributes('aria-disabled')).toBe('true')

    await click(view, 'Layout')
    await action(view, 'Pin to top')
    await click(view, 'Layout')
    expect(view.text()).toContain('Your layout changes are kept in this browser only.')
    expect(item('Show automatic order').attributes('aria-disabled')).not.toBe('true')
    expect(item('Reset layout').attributes('aria-disabled')).not.toBe('true')
    localStorage.removeItem(artifactKey)
  })

  it('distinguishes logged prefixes from reserved sections and persists individual folds', async () => {
    const data = {
      m1: Object.fromEntries(
        ['Z/a/b', 'No prefix/test', 'loss', 'Pinned/x', 'Hidden/x', 'A/x', 'Z/x'].map((key) => [
          key,
          points(0, 1),
        ]),
      ),
    }
    const { wrapper: view } = await mountMetrics(data, undefined, artifact)
    expect(titles(view)).toEqual(['Z', 'No prefix', 'No prefix', 'Pinned', 'Hidden', 'A'])
    expect(chartNames(view).slice(0, 2)).toEqual(['Z/a/b', 'Z/x'])
    await view.findAll('.section-header')[1]!.trigger('click')
    expect(chartNames(view)).toContain('loss')
    expect(chartNames(view)).not.toContain('No prefix/test')
    view.unmount()
    const { wrapper: reopened } = await mountMetrics(data, undefined, artifact)
    expect(chartNames(reopened)).toEqual(['Z/a/b', 'Z/x', 'loss', 'Pinned/x', 'Hidden/x', 'A/x'])
  })

  it('edits the group until an own layout is copied and confirmed for deletion', async () => {
    const save = vi.fn(async () => {})
    const load = vi.fn(async () => copy)
    const { wrapper: view } = await mountMetrics(sample, undefined, {
      kind: 'tracker',
      experimentId: 'm1',
      load,
      save,
    })
    expect(titles(view)).toEqual(['Pinned', 'val', 'No prefix'])
    expect(view.findAll('.wide')).toHaveLength(1)
    await action(view, 'Unpin')
    const unpinned = { ...initial, pinned: ['not-here'] }
    expect(save).toHaveBeenLastCalledWith('g', false, unpinned)
    await click(view, 'Layout · tts')
    await click(view, 'Use own layout')
    expect(save).toHaveBeenLastCalledWith('g', true, unpinned)
    await action(view, 'Pin to top', 1)
    expect(save).toHaveBeenLastCalledWith('g', true, {
      ...initial,
      pinned: ['not-here', 'val/loss'],
    })
    expect(chartNames(view)[0]).toBe('val/loss')
    await click(view, 'Layout · this experiment')
    await click(view, 'Back to group layout')
    await click(view, 'Cancel')
    expect(save).toHaveBeenCalledTimes(3)
    await click(view, 'Layout · this experiment')
    await click(view, 'Back to group layout')
    await click(view, 'Back to group layout')
    expect(save).toHaveBeenLastCalledWith('g', true, null)
    expect(chartNames(view)[0]).toBe('train/loss')
  })

  it('ignores own layouts in a group comparison and refreshes the group after a failed write', async () => {
    const save = vi.fn().mockRejectedValue(new Error('offline'))
    const load = vi
      .fn()
      .mockResolvedValue({ ...copy, layout: { ...automatic, pinned: ['val/loss'] } })
    const { wrapper: view, store } = await mountMetrics(
      { ...sample, m2: { lr: points(0, 2) } },
      undefined,
      { kind: 'tracker', load, save },
    )
    expect(chartNames(view)[0]).toBe('train/loss')
    await action(view, 'Hide')
    expect(save).toHaveBeenCalledWith('g', false, { ...initial, hidden: ['train/loss'] })
    expect(chartNames(view)).toContain('train/loss')
    expect(notify).toHaveBeenCalledWith(expect.objectContaining({ severity: 'error' }))
    load.mockResolvedValue({ ...copy, group_layout: { ...initial, hidden: ['lr'] } })
    await store.refresh()
    await settle()
    expect(chartNames(view)).not.toContain('lr')
    await view.findAll('.section-header')[0]!.trigger('click')
    expect(openView('luml.experiments.view.g').folded).toEqual(['pinned'])
    expect(localStorage.getItem('g')).toBeNull()
    await click(view, 'Layout · tts')
    expect(view.text()).not.toContain('Use own layout')
  })

  it('places a newly logged name in its section without changing a saved layout', async () => {
    const {
      wrapper: view,
      source,
      store,
    } = await mountMetrics(sample, undefined, { kind: 'groups' })
    await action(view, 'Pin to top', 1)
    source.data.m1 = { ...sample.m1, 'train/accuracy': points(0, 3) }
    await store.refresh()
    await settle()
    expect(chartNames(view)).toEqual(['val/loss', 'train/loss', 'train/accuracy', 'lr'])
    expect(openView('luml.experiments.view.groups').layout?.pinned).toEqual(['val/loss'])
  })

  it('finds hidden panels and restores the saved arrangement after temporary automatic order', async () => {
    const { wrapper: view } = await mountMetrics(sample, undefined, { kind: 'groups' })
    await action(view, 'Full width')
    await action(view, 'Pin to top', 1)
    await action(view, 'Hide', 1)
    const key = 'luml.experiments.view.groups'
    expect(openView(key).layout).toEqual({
      ...automatic,
      pinned: ['val/loss'],
      hidden: ['train/loss'],
      wide: ['train/loss'],
    })
    await view.get('input').setValue('TRAIN')
    expect(titles(view)).toEqual(['Hidden'])
    await click(view, 'Show')
    await view.get('input').setValue('')
    expect(view.find('.wide').exists()).toBe(true)
    await click(view, 'Layout')
    await click(view, 'Show automatic order')
    expect(titles(view)).toEqual(['train', 'val', 'No prefix'])
    expect(view.find('.wide').exists()).toBe(false)
    await view.get('[aria-label="Panel menu"]').trigger('click')
    expect(view.text()).toContain('Export PNG')
    expect(view.text()).not.toContain('Log scale')
    expect(view.text()).not.toContain('Pin to top')
    expect(openView(key).layout?.pinned).toEqual(['val/loss'])
    await click(view, 'Layout · automatic')
    await click(view, 'Show saved layout')
    expect(titles(view)[0]).toBe('Pinned')
  })

  it('restores all five saved pins in order when reloaded in automatic order', async () => {
    const data = { m1: metrics(5) }
    const pinned = ['metric_3', 'metric_1', 'metric_4', 'metric_0', 'metric_2']
    saveView(artifactKey, 'Run', { folded: [], layout: { ...automatic, pinned } })
    const { wrapper: view } = await mountMetrics(data, undefined, artifact)
    expect(titles(view)).toEqual(['Pinned'])
    expect(chartNames(view)).toEqual(pinned)

    await click(view, 'Layout')
    await click(view, 'Show automatic order')
    expect(view.findAll('button').map((button) => button.text())).toContain('Layout · automatic')
    expect(titles(view)).toEqual(['No prefix'])
    expect(chartNames(view)).toEqual(Object.keys(data.m1))

    // Reload the page's modules and stores while keeping both browser storage areas.
    view.unmount()
    vi.resetModules()
    setActivePinia(createPinia())
    const { wrapper: reloaded } = await mountMetrics(data, undefined, artifact)
    expect(titles(reloaded)).toEqual(['Pinned'])
    expect(chartNames(reloaded)).toEqual(pinned)
    expect(reloaded.findAll('[aria-label="Panel menu"]')).toHaveLength(5)
  })

  it('keeps an uploaded panel unpinned only in the browser that unpinned it', async () => {
    const uploaded = { ...copy, layout: { ...automatic, pinned: ['val/loss'] } }
    const openArtifact = () =>
      mountMetrics(
        sample,
        (source) => {
          source.layoutCopies.m1 = uploaded
        },
        artifact,
      )
    const { wrapper: view } = await openArtifact()
    expect(titles(view)[0]).toBe('Pinned')
    expect(chartNames(view)[0]).toBe('val/loss')
    await action(view, 'Unpin')
    expect(titles(view)).not.toContain('Pinned')
    view.unmount()

    const { wrapper: reopened } = await openArtifact()
    expect(titles(reopened)).toEqual(['train', 'val', 'No prefix'])
    expect(chartNames(reopened)).toEqual(['train/loss', 'val/loss', 'lr'])
    reopened.unmount()

    localStorage.clear()
    sessionStorage.clear()
    const { wrapper: colleague } = await openArtifact()
    expect(titles(colleague)[0]).toBe('Pinned')
    expect(chartNames(colleague)[0]).toBe('val/loss')
  })

  it('keeps a shared layout separate until changed, then resets to the uploaded copy', async () => {
    const original = { ...automatic, wide: ['lr'] }
    saveView(artifactKey, 'Run', { folded: [], layout: original })
    const link = await makeLayoutLink(location.href, Object.keys(sample.m1), {
      ...automatic,
      hidden: Object.keys(sample.m1),
    })
    history.replaceState(null, '', link!)
    const { wrapper: view } = await mountMetrics(
      sample,
      (source) => {
        source.layoutCopies.m1 = { ...copy, layout: initial }
      },
      artifact,
    )
    const filter = await vi.waitFor(() => view.get('[data-testid="metric-filter"]'))
    expect(chartNames(view)).toEqual([])
    expect(openView(artifactKey).layout).toEqual(original)
    await filter.setValue('train')
    await click(view, 'Show')
    expect(openView(artifactKey).layout?.hidden).toHaveLength(2)
    expect(location.hash).toBe('')
    const writeText = vi.fn()
    vi.stubGlobal('navigator', { ...navigator, clipboard: { writeText } })
    await click(view, 'Copy link to this view')
    expect(
      await readLayoutLink(new URL(writeText.mock.calls[0]![0]).hash, Object.keys(sample.m1)),
    ).toEqual(openView(artifactKey).layout)
    await filter.setValue('')
    await click(view, 'Layout')
    await click(view, 'Reset layout')
    await click(view, 'Reset layout')
    expect(openView(artifactKey).layout).toBeNull()
    expect(titles(view)).toEqual(['Pinned', 'val', 'No prefix'])
  })

  it('checks a link opened in the same tab and restores the local view for a stale link', async () => {
    const { wrapper: view } = await mountMetrics(sample, undefined, artifact)
    await action(view, 'Hide')
    const url = await makeLayoutLink(location.href, Object.keys(sample.m1), automatic)
    location.hash = new URL(url!).hash
    await settle()
    expect(chartNames(view)).toContain('train/loss')
    location.hash = '#layout=broken'
    await settle()
    expect(chartNames(view)).not.toContain('train/loss')
    expect(notify).toHaveBeenCalledWith(
      expect.objectContaining({
        detail: 'This link was made for a different set of panels.',
      }),
    )
  })

  it('shows a Flow archive copy without edit controls', async () => {
    const { wrapper: view } = await mountMetrics(sample, (source) => {
      source.layoutCopies.m1 = { ...copy, layout: initial }
    })
    expect(titles(view)[0]).toBe('Pinned')
    await view.get('[aria-label="Panel menu"]').trigger('click')
    expect(view.text()).toContain('Log scale')
    expect(view.text()).toContain('Add metric…')
    expect(view.text()).not.toContain('Unpin')
    expect(view.text()).not.toContain('Full width')
    expect(view.text()).not.toContain('Hide')
    await click(view, 'Layout')
    expect(view.text()).toContain('Show automatic order')
    expect(view.text()).not.toContain('Reset layout')
    expect(view.text()).not.toContain('Copy link')
  })
})

describe('own and group layouts', () => {
  // Keeps the layouts of one group the way the Flow server does.
  function tracker() {
    const server = {
      group: initial as LayoutCopy['layout'],
      own: {} as Record<string, LayoutCopy['layout']>,
    }
    const saves: (string | undefined)[] = []
    const source = (experimentId?: string) => ({
      kind: 'tracker' as const,
      experimentId,
      load: vi.fn(async () => ({
        ...copy,
        group_layout: server.group,
        layout: (experimentId && server.own[experimentId]) || null,
      })),
      save: vi.fn(async (_: string, own: boolean, layout: LayoutCopy['layout']) => {
        saves.push(own ? experimentId : 'group')
        if (own) server.own[experimentId!] = layout
        else server.group = layout
      }),
    })
    const open = (id: 'm1' | 'm2') =>
      mountMetrics({ [id]: sample.m1 } as Record<string, ExperimentPoints>, undefined, source(id))
    return { server, saves, source, open }
  }

  it('keeps every layout change of an own layout out of the group', async () => {
    const { server, saves, open } = tracker()
    const { wrapper: view, store } = await open('m1')
    await click(view, 'Layout · tts')
    await click(view, 'Use own layout')
    await action(view, 'Unpin')
    await action(view, 'Hide')
    await store.refresh()
    await settle()
    await click(view, 'Hidden · 1')
    await vi.waitFor(() => expect(view.find('.hidden-list').exists()).toBe(true))
    await click(view, 'Show')
    await action(view, 'Full width')
    await action(view, 'Log scale')
    await action(view, 'Add metric…')
    await view.get('.picker-row [role="checkbox"]').trigger('click')
    await settle()
    await view.get('[aria-label^="Remove "]').trigger('click')
    await settle()
    await click(view, 'Layout · this experiment')
    await click(view, 'Reset layout')
    expect(view.text()).toContain('go back to the automatic layout for this experiment.')
    await click(view, 'Reset layout')
    expect(saves).toEqual(Array(9).fill('m1'))
    expect(server.group).toEqual(initial)
    expect(server.own.m1).toEqual(automatic)

    server.group = { ...automatic, hidden: ['lr'] }
    await store.refresh()
    await settle()
    expect(chartNames(view)).toContain('lr')
    expect(view.text()).toContain('Layout · this experiment')
  })

  it('keeps an own layout when a refresh that started before it answers late', async () => {
    const { server, saves, source } = tracker()
    const panels = source('m1')
    const { wrapper: view, store } = await mountMetrics(sample, undefined, panels)
    let answer = () => {}
    const stale = { ...copy, layout: null }
    panels.load.mockImplementationOnce(
      () => new Promise((resolve) => (answer = () => resolve(stale))),
    )
    await store.refresh()
    await click(view, 'Layout · tts')
    await click(view, 'Use own layout')
    answer()
    await settle()
    expect(view.text()).toContain('Layout · this experiment')
    await action(view, 'Hide')
    expect(saves).toEqual(['m1', 'm1'])
    expect(server.group).toEqual(initial)
  })

  it('resets what the confirmation named when the layout changes meanwhile', async () => {
    const { server, saves, open } = tracker()
    server.own.m1 = initial
    const { wrapper: view, store } = await open('m1')
    await click(view, 'Layout · this experiment')
    await click(view, 'Reset layout')
    server.own.m1 = null
    await store.refresh()
    await settle()
    await click(view, 'Reset layout')
    expect(server.group).toEqual(initial)
    expect(saves).not.toContain('group')
  })

  it('keeps the view settings of an own layout apart from the group', async () => {
    const { open } = tracker()
    const smooth = (view: VueWrapper, value: number) =>
      view.getComponent({ name: 'LuiSlider' }).vm.$emit('update:modelValue', value)
    const shown = (view: VueWrapper) => view.get('.setting-value').text()

    const { wrapper: first } = await open('m1')
    smooth(first, 30)
    await click(first, 'Layout · tts')
    await click(first, 'Use own layout')
    expect(shown(first)).toBe('0.3')
    smooth(first, 80)
    await first.findAll('.section-header')[0]!.trigger('click')
    await click(first, 'Layout · this experiment')
    await click(first, 'Show automatic order')
    first.unmount()

    const { wrapper: second } = await open('m2')
    expect(shown(second)).toBe('0.3')
    expect(second.findAll('.section-header[aria-expanded="false"]')).toHaveLength(0)
    expect(second.text()).toContain('Layout · tts')
    smooth(second, 50)
    second.unmount()

    const { wrapper: again } = await open('m1')
    expect(shown(again)).toBe('0.8')
    await click(again, 'Layout · automatic')
    await click(again, 'Show saved layout')
    await click(again, 'Layout · this experiment')
    await click(again, 'Back to group layout')
    await click(again, 'Back to group layout')
    expect(shown(again)).toBe('0.5')
    expect(again.findAll('.section-header[aria-expanded="false"]')).toHaveLength(0)
  })

  it('says whom a layout change affects', async () => {
    const { open } = tracker()
    const { wrapper: view } = await open('m1')
    const group = 'Changes apply to every experiment in tts.'
    const own = 'Changes apply only to this experiment.'
    expect(view.find(`[aria-label="Layout · tts. ${group}"]`).exists()).toBe(true)
    await click(view, 'Layout · tts')
    expect(view.get('.layout-hint').text()).toBe(group)
    await click(view, 'Use own layout')
    expect(view.find(`[aria-label="Layout · this experiment. ${own}"]`).exists()).toBe(true)
    await click(view, 'Layout · this experiment')
    expect(view.get('.layout-hint').text()).toBe(own)
  })
})

describe('LUML comparison layouts', () => {
  const collection = { kind: 'collection', id: 'c1', name: 'Speech' } as const
  const older = { ...copy, group_layout_ms: 9, layout: { ...automatic, pinned: ['lr'] } }
  const newer = {
    ...older,
    group_layout_ms: 10,
    group_layout: { ...automatic, pinned: ['val/loss'] },
  }
  const other = { ...older, group_id: 'asr', group_name: 'asr' }

  async function compare(first: LayoutCopy, second?: LayoutCopy) {
    wrapper?.unmount()
    const { wrapper: view } = await mountMetrics(
      { ...sample, m2: { lr: points(0, 2) } },
      (source) => {
        source.layoutCopies.m1 = first
        if (second) source.layoutCopies.m2 = second
      },
      collection,
    )
    return view
  }

  it('uses the newest group copy until saved, isolates groups and resets to a later copy', async () => {
    const view = await compare(newer, older)
    expect(chartNames(view)[0]).toBe('val/loss')
    await action(view, 'Hide')
    expect(openView('luml.experiments.view.group.g').layout?.hidden).toEqual(['val/loss'])
    expect(chartNames(await compare(other, other))).toContain('val/loss')
    const mixed = await compare(older, other)
    expect(chartNames(mixed)).toEqual(['lr', 'train/loss', 'val/loss'])
    expect(chartNames(await compare(older))).toEqual(['train/loss', 'val/loss', 'lr'])
    const latest = { ...older, group_layout_ms: 12 }
    const reopened = await compare(older, latest)
    expect(chartNames(reopened)).not.toContain('val/loss')
    await click(reopened, 'Layout · tts')
    await click(reopened, 'Reset layout')
    await click(reopened, 'Reset layout')
    expect(chartNames(reopened)).toEqual(['train/loss', 'val/loss', 'lr'])
    expect(titles(reopened)[0]).toBe('Pinned')
  })

  it('shares a collection override across mixed groups and old artifacts only', async () => {
    const mixed = await compare(older, { ...other, layout: null })
    expect(titles(mixed)).not.toContain('Pinned')
    await action(mixed, 'Hide')
    expect(openView('luml.experiments.view.collection.c1').layout?.hidden).toEqual(['train/loss'])
    expect(chartNames(await compare(other))).not.toContain('train/loss')
    expect(chartNames(await compare(older, newer))).toContain('train/loss')
    expect(openView(artifactKey).layout).toBeNull()
  })
})

describe('line chart settings', () => {
  it('saves log scale locally on an artifact and keeps smoothing and time after a reload', async () => {
    const { wrapper: view, source } = await mountMetrics(sample, undefined, artifact)
    const first = plots(view)[0] as HTMLElement
    viewport.setVisible(first, true)
    await settle()
    await action(view, 'Log scale')
    expect(mock.lastCall(first).layout.yaxis).toMatchObject({ type: 'log' })
    view.getComponent({ name: 'LuiSlider' }).vm.$emit('update:modelValue', 60)
    await settle()
    expect(mock.lastCall(first).traces[0]?.opacity).toBe(0.3)
    expect(mock.lastCall(first).traces[1]?.y).toEqual([null, 1, 1.4, 2.04, 2.824, 3.6944])
    view.getComponent({ name: 'LuiSelect' }).vm.$emit('update:modelValue', 'time')
    await settle()
    expect(source.bucketCalls.at(-1)?.include_time).toBe(true)
    expect(view.text()).toContain(
      'No time was logged for this metric. Switch the X axis to Step to see it.',
    )
    view.unmount()
    const { wrapper: reopened } = await mountMetrics(sample, undefined, artifact)
    expect(reopened.get('.setting-value').text()).toBe('0.6')
    expect(reopened.getComponent({ name: 'LuiSelect' }).props('modelValue')).toBe('time')
    expect(
      reopened.findAllComponents(DynamicMetricsItem).map((item) => item.props('logScale')),
    ).toEqual([true, false, false])
    expect(
      reopened
        .findAllComponents(DynamicMetricsItem)
        .every((item) => item.props('smoothing') === 0.6),
    ).toBe(true)
    await click(reopened, 'Layout')
    await click(reopened, 'Reset layout')
    await click(reopened, 'Reset layout')
    expect(openView(artifactKey)).toMatchObject({ layout: null, smoothing: 0.6, xAxis: 'time' })
  })

  it('searches and combines metrics, preserves absent names, and removes from the legend', async () => {
    const save = vi.fn(async () => {})
    const layout = { ...automatic, added: { 'val/loss': ['missing'] } }
    const { wrapper: view } = await mountMetrics(sample, undefined, {
      kind: 'tracker',
      load: async () => ({ ...copy, group_layout: layout }),
      save,
    })
    await action(view, 'Add metric…', 1)
    await view.get('[placeholder="Search metrics"]').setValue('TRAIN')
    expect(view.findAll('.picker-row').map((row) => row.text())).toEqual(['train/loss'])
    await view.get('.picker-row [role="checkbox"]').trigger('click')
    await settle()
    const combined = view.findAllComponents(DynamicMetricsItem)[1]!
    expect(combined.props('added')).toEqual(['train/loss'])
    expect(combined.props('fullRange')).toEqual({ first: 0, last: 5 })
    expect(save).toHaveBeenLastCalledWith('g', false, {
      ...layout,
      added: { 'val/loss': ['missing', 'train/loss'] },
    })
    await combined.get('[aria-label="Remove train/loss"]').trigger('click')
    await settle()
    expect(save).toHaveBeenLastCalledWith('g', false, layout)
    expect(combined.props('added')).toEqual([])
  })

  it('keeps archive chart changes separate from the live group layout', async () => {
    const archive = () =>
      mountMetrics(sample, (source) => {
        source.layoutCopies.m1 = {
          ...copy,
          layout: { ...initial, log_scale: ['train/loss'], added: { 'train/loss': ['lr'] } },
        }
      })
    const { wrapper: view } = await archive()
    expect(view.getComponent(DynamicMetricsItem).props('logScale')).toBe(true)
    await action(view, 'Log scale')
    await view.get('[aria-label="Remove lr"]').trigger('click')
    view.unmount()
    const { wrapper: reopened } = await archive()
    expect(reopened.getComponent(DynamicMetricsItem).props('logScale')).toBe(false)
    expect(reopened.getComponent(DynamicMetricsItem).props('added')).toEqual([])
    expect(titles(reopened)[0]).toBe('Pinned')
    reopened.unmount()
    const { wrapper: live } = await mountMetrics(sample, undefined, {
      kind: 'tracker',
      load: async () => ({ ...copy, group_layout: { ...initial, log_scale: ['train/loss'] } }),
      save: vi.fn(),
    })
    expect(live.getComponent(DynamicMetricsItem).props('logScale')).toBe(true)
  })

  it('exports the combined plot as a labeled figure and CSV data', async () => {
    saveView(artifactKey, 'Run', {
      folded: [],
      layout: { ...automatic, added: { 'train/loss': ['lr'] } },
      smoothing: 0.5,
    })
    const { wrapper: view } = await mountMetrics(sample, undefined, artifact)
    viewport.setVisible(plots(view)[0]!, true)
    await settle()
    for (const format of ['PNG', 'SVG']) {
      await action(view, 'Export ' + format)
      expect(mock.plotly.downloadImage).toHaveBeenLastCalledWith(
        expect.objectContaining({
          layout: expect.objectContaining({ showlegend: true, title: { text: 'train/loss, lr' } }),
        }),
        expect.objectContaining({ format: format.toLowerCase(), filename: 'train_loss' }),
      )
    }
    await action(view, 'Export CSV')
    expect(download).toHaveBeenCalledWith(expect.any(Blob), 'train_loss.csv')
    const csv = await new Promise<string>((resolve) => {
      const reader = new FileReader()
      reader.onload = () => resolve(String(reader.result))
      reader.readAsText(download.mock.calls[0]![0])
    })
    expect(csv).toContain('experiment,metric,first_step,last_step,count,min,max,value,smoothed')
    expect(csv).toContain('m1,train/loss,1,1,1,1,1,1,0.5')
    expect(csv).toContain('m1,lr,1,1,1,1,1,1,0.5')
  })
})

describe('media panels', () => {
  async function mountMedia(withLines = false) {
    const { default: ExperimentPanels } = await import('../ExperimentPanels.vue')
    const { ExperimentSnapshotApiProvider } =
      await import('@/providers/ExperimentSnapshotApiProvider')
    const { ThemeKey } = await import('@/lib/theme/ThemeProvider')
    const read = vi.fn(async () => new Blob(['frame']))
    const service = {
      getExperimentMetricCatalog: async (id: string) => ({
        revision: 5,
        bucket_min_level: 3,
        bucket_max_level: 12,
        skipped_rows: 0,
        metrics: withLines
          ? ['train/loss', 'val/loss'].map((key) => ({
              key,
              first_step: 0,
              last_step: 1,
              count: 2,
              min: 0,
              max: 1,
              writes: 1,
            }))
          : [],
        media:
          id === 'a'
            ? [
                { key: 'samples/image', kind: 'image', position: withLines ? 2 : 1 },
                { key: 'sound', kind: 'audio', position: withLines ? 4 : 2 },
                { key: 'clip', kind: 'video', position: withLines ? 5 : 3 },
              ]
            : [{ key: 'samples/image', kind: 'image', position: withLines ? 2 : 1 }],
      }),
      getMediaItems: vi.fn(async (id: string, key: string) => {
        const steps = key === 'sound' ? [200, 300, 400] : id === 'b' ? [300] : [300, 400]
        return steps.map((step) => ({
          item: 'one',
          step,
          file_path: `_media/panels/${id}-${key}-${step}.png`,
          size: 5,
          logged_ms: 1,
        }))
      }),
      getAttachmentContent: read,
    }
    const provider = new ExperimentSnapshotApiProvider(
      service as unknown as ConstructorParameters<typeof ExperimentSnapshotApiProvider>[0],
    )
    await provider.init({
      artifacts: ['a', 'b'].map((id) => ({ id, dynamicMetrics: [], staticParams: {} })),
    })
    useEvalsStore().setProvider(provider)
    vi.spyOn(URL, 'createObjectURL').mockReturnValue('blob:frame')
    vi.spyOn(URL, 'revokeObjectURL').mockImplementation(() => {})
    wrapper = mount(ExperimentPanels, {
      props: {
        modelsInfo: { a: { name: 'First', color: 'blue' }, b: { name: 'Second', color: 'red' } },
        panelSource: { kind: 'collection', name: 'test', id: 'test' },
      },
      global: {
        directives: { tooltip: {} },
        provide: { [ThemeKey]: theme },
        stubs: {
          DynamicMetricsItemContent: ContentStub,
          teleport: { template: '<div><slot /></div>' },
          LuiDialog: {
            props: ['visible', 'header'],
            template: '<div v-if="visible">{{header}}<slot/></div>',
          },
        },
      },
    })
    await settle()
    return { view: wrapper, service }
  }

  it('interleaves media with line charts and offers layout actions without chart options', async () => {
    const { view } = await mountMedia(true)
    expect(titles(view)).toEqual(['train', 'samples', 'val', 'No prefix'])
    expect(chartNames(view)).toEqual(['train/loss', 'val/loss'])
    await view.findAll('[aria-label="Panel menu"]')[1]!.trigger('click')
    await settle()
    expect(view.text()).not.toContain('Export PNG')
    expect(view.text()).not.toContain('Add metric')
    await click(view, 'Pin to top')
    expect(titles(view)[0]).toBe('Pinned')
    expect(view.get('.section').text()).toContain('First · one')
  })

  it('shows only exact steps across panels, names both experiments and downloads the selected image', async () => {
    const { view, service } = await mountMedia()
    expect(view.text()).toContain('First · one')
    expect(view.text()).toContain('Second · one')
    expect(view.text()).toContain('Not logged at step 400')
    expect(view.findAll('img')).toHaveLength(1)
    expect(view.find('audio').exists()).toBe(true)
    expect(view.find('video').exists()).toBe(true)
    const slider = view
      .findAllComponents({ name: 'MediaPanel' })[1]!
      .getComponent({ name: 'LuiSlider' })
    slider.vm.$emit('update:modelValue', 1)
    await settle()
    expect(view.findAll('img')).toHaveLength(2)
    expect(view.findAll('.slider > span').map((s) => s.text())).toEqual(['300', '300', '300'])
    expect(service.getAttachmentContent).toHaveBeenCalledWith('b', {
      file_path: '_media/panels/b-samples/image-300.png',
    })
    await view.findAll('[aria-label="Open preview"]')[1]!.trigger('click')
    expect(view.text()).toContain('samples/image · Second · one · step 300')
    await view
      .findAll('button')
      .find((b) => b.text() === 'Download')!
      .trigger('click')
    expect(download).toHaveBeenCalledWith(expect.any(Blob), 'Second · one_step_300.png')
    slider.vm.$emit('update:modelValue', 0)
    await settle()
    expect(view.findAll('img')).toHaveLength(0)
    expect(view.text()).toContain('Not logged at step 200')
  })

  it('keeps grid gaps for linked steps, limits picks to four, and restores view and picks', async () => {
    const { view } = await mountMedia()
    const panel = view.findAllComponents({ name: 'MediaPanel' })[0]!
    const mode = panel.getComponent({ name: 'LuiSegmentedControl' })
    mode.vm.$emit('update:modelValue', 'grid')
    await settle()
    const cells = panel
      .findAll('.grid > *')
      .map(
        (cell) => cell.element.querySelector('button')?.getAttribute('aria-label') ?? cell.text(),
      )
    // Only the audio panel logged step 200.
    expect(cells.slice(0, 4)).toEqual(['Step', '200', '300', '400'])
    expect(cells.slice(4, 8)).toEqual(['First · one', '–', 'Open step 300', 'Open step 400'])
    expect(cells.slice(8)).toEqual(['Second · one', '–', 'Open step 300', '–'])
    mode.vm.$emit('update:modelValue', 'compare')
    await settle()
    expect(panel.text()).toContain('Pick two to four items to see them side by side.')
    for (let i = 0; i < 4; i++) await panel.get('.add').trigger('click')
    expect(panel.find('.add').exists()).toBe(false)
    expect(panel.findAll('.pick')).toHaveLength(4)
    await panel.get('[aria-label="Remove from compare"]').trigger('click')
    const saved = openView('luml.experiments.view.collection.test').media?.['samples/image']
    expect(saved?.view).toBe('compare')
    expect(saved?.picked).toHaveLength(3)
    expect(saved?.picked[0]).toEqual({ modelId: 'b', item: 'one', step: 300 })
  })
})

it('compares distributions at exact steps, switches range, and exports the panel without line settings', async () => {
  const { ExperimentSnapshotApiProvider } =
    await import('@/providers/ExperimentSnapshotApiProvider')
  vi.stubGlobal('devicePixelRatio', 2)
  const distributions = [{ key: 'weights/linear', position: 1 }]
  const service = {
    getExperimentMetricCatalog: async () => ({
      revision: 5,
      bucket_min_level: 3,
      bucket_max_level: 12,
      skipped_rows: 0,
      metrics: [],
      distributions,
    }),
    getDistributionPoints: vi.fn(async (id: string) => [
      {
        step: 0,
        min: -1,
        max: 1,
        counts: id === 'a' ? [10, 90] : [50, 50],
        nan_count: 0,
        inf_count: 0,
        logged_ms: 1,
      },
      ...(id === 'a'
        ? [{ step: 6, min: 50, max: 50, counts: [1], nan_count: 2, inf_count: 1, logged_ms: 2 }]
        : []),
    ]),
  }
  const provider = new ExperimentSnapshotApiProvider(
    service as unknown as ConstructorParameters<typeof ExperimentSnapshotApiProvider>[0],
  )
  await provider.init({
    artifacts: ['a', 'b'].map((id) => ({ id, dynamicMetrics: [], staticParams: {} })),
  })
  useEvalsStore().setProvider(provider)
  const { default: ExperimentPanels } = await import('../ExperimentPanels.vue')
  const { ThemeKey } = await import('@/lib/theme/ThemeProvider')
  const view = (wrapper = mount(ExperimentPanels, {
    props: {
      modelsInfo: { a: { name: 'First', color: 'blue' }, b: { name: 'Second', color: 'red' } },
      panelSource: { kind: 'collection', name: 'test', id: 'distributions' },
    },
    global: {
      directives: { tooltip: {} },
      provide: { [ThemeKey]: theme },
      stubs: {
        DynamicMetricsItemContent: ContentStub,
        teleport: { template: '<div><slot /></div>' },
      },
    },
  }))
  await settle()
  expect(titles(view)).toEqual(['weights'])
  expect(view.text()).toContain('NaN or infinite values at step 6')
  expect(view.text()).toContain(
    'Axis truncated to show the main distribution: 0.5% of the values lie outside, from -1 to 50.',
  )
  const plot = view.get('.heatmap').element as HTMLElement
  const maps = mock.lastCall(plot).traces.filter((t) => t.type === 'heatmap')
  expect(maps).toHaveLength(2)
  const arrows = mock.lastCall(plot).traces.filter((t) => t.mode === 'markers')
  expect(arrows).toMatchObject([
    {
      marker: { symbol: 'triangle-up' },
      text: [expect.stringMatching(/^Step 6<br>100% of the values lie above .*, up to 50$/)],
    },
  ])
  // Both runs share the axis, so both show where it is cut.
  expect(mock.lastCall(plot).layout.shapes).toMatchObject([
    { xref: 'x domain', y0: 1, y1: 1 },
    { xref: 'x2 domain', y0: 1, y1: 1 },
  ])
  mock.fire(plot, 'plotly_click', {
    points: [{ data: arrows[0], pointNumber: 0, customdata: arrows[0]!.customdata[0] }],
  })
  await settle()
  expect(view.get('header').text()).toContain('Step 6')
  mock.fire(plot, 'plotly_click', { points: [{ data: maps[0], pointNumber: [0, 0] }] })
  await settle()
  const bars = view.get('.histogram').element as HTMLElement
  expect(mock.lastCall(bars).traces.map((t) => t.type)).toEqual(['bar', 'bar'])
  await click(view, 'Show full range')
  expect(view.text()).toContain('Full range shown')
  const { traces: whole, layout } = mock.lastCall(plot)
  expect(whole.some((t) => t.mode === 'markers')).toBe(false)
  expect(layout.shapes).toEqual([])
  const cutRows = maps[0]!.y.length
  expect(whole[0]!.y.length).toBeGreaterThan(cutRows)
  expect(whole[0]!.z.slice(0, cutRows).map((row: number[]) => row[0])).toEqual(
    maps[0]!.z.map((row: number[]) => expect.closeTo(row[0]!, 10)),
  )
  const data = whole[0]
  mock.fire(plot, 'plotly_click', { points: [{ data, pointNumber: [0, 1] }] })
  await settle()
  expect(view.get('header').text()).toContain('Step 6')
  expect(mock.lastCall(bars).traces).toHaveLength(1)
  expect(mock.lastCall(bars).traces[0]?.y).toContain(1)
  await view.get('[aria-label="Panel menu"]').trigger('click')
  await settle()
  expect(view.text()).not.toContain('Log scale')
  expect(view.text()).not.toContain('Add metric')
  await click(view, 'Export PNG')
  await action(view, 'Export SVG')
  for (const format of ['png', 'svg']) {
    expect(mock.plotly.downloadImage).toHaveBeenCalledWith(
      expect.objectContaining({
        data: expect.arrayContaining([
          expect.objectContaining({ type: 'bar' }),
          expect.objectContaining({ type: 'heatmap' }),
        ]),
      }),
      expect.objectContaining({ format, filename: 'weights_linear' }),
    )
  }
  await action(view, 'Export CSV')
  const [blob, filename] = download.mock.calls[download.mock.calls.length - 1]!
  expect(filename).toBe('weights_linear.csv')
  const csv = await new Promise<string>((resolve) => {
    const reader = new FileReader()
    reader.onload = () => resolve(String(reader.result))
    reader.readAsText(blob)
  })
  expect(csv).toContain('First,weights/linear,6,50,50,[1],2,1,2')
  expect(csv).toContain('Second,weights/linear,0,-1,1,"[50,50]",0,0,1')
  await action(view, 'Hide')
  expect(view.find('.heatmap').exists()).toBe(false)
})

it('lists checkpoints even without panels and only offers local tracker actions on available files', async () => {
  const available = {
    step: 750,
    path: 's3://bucket/model',
    size: null,
    logged_ms: 10000,
    format: null,
    exists: null,
    reruns: [{ id: 'b', group_id: 'tts', name: 'Second' }],
  }
  const checkpoints = [
    { ...available, step: 250, path: 'missing.pt', exists: false, reruns: [] },
    available,
  ]
  const { wrapper: view } = await mountMetrics({ a: {} }, (source) => {
    const read = source.getMetricCatalogs.getMockImplementation()!
    source.getMetricCatalogs.mockImplementation(async (...args) => {
      const results = await read(...args)
      for (const r of results) if (r.ok) r.value.checkpoints = checkpoints
      return results
    })
  })
  await view
    .findAll('button')
    .find((b) => b.text() === 'Checkpoints · 2')!
    .trigger('click')
  await settle()
  expect(view.text()).toContain('s3://bucket/model')
  expect(view.text()).not.toContain('Re-run from this checkpoint')
  expect(view.find('a').exists()).toBe(false)
  await view.setProps({ experimentUrl: (id: string, group: string) => '/' + group + '/' + id })
  const rows = view.findAll('.checkpoint-row')
  expect(rows[0]!.text()).toContain('File not found')
  expect(rows[0]!.find('button').exists()).toBe(false)
  expect(rows[1]!.get('a').attributes('href')).toBe('/tts/b')
  await rows[1]!.get('button').trigger('click')
  expect(view.emitted('rerun')).toEqual([[available]])
})
