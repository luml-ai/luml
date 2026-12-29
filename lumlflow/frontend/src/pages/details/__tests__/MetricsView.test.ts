import { mount } from '@vue/test-utils'
import { defineComponent, h, nextTick, reactive } from 'vue'
import { afterEach, describe, expect, it, vi } from 'vitest'
import { ExperimentPanels } from '@luml/experiments'
import MetricsView from '../MetricsView.vue'

const harness = vi.hoisted(() => ({
  metrics: null as unknown as {
    loading: boolean
    catalogs: { catalogs: Map<string, unknown>; errors: Map<string, unknown> } | null
    metricsNames: string[]
    statuses: { modelId: string }[]
  },
}))

vi.mock('vue-router', () => ({
  useRouter: () => ({
    resolve: ({ params }: { params: Record<string, string> }) => ({
      href: `/experiments/${params.groupId}/${params.experimentId}/metrics`,
    }),
  }),
}))

vi.mock('@/store/experiment', () => ({
  useExperimentStore: () => ({
    experiment: { id: 'e1', name: 'Run 1', dynamic_params: { stale_key: 1 } },
  }),
}))
vi.mock('@luml/experiments', () => ({
  useDynamicMetricsStore: () => harness.metrics,
  ExperimentPanels: defineComponent({
    props: { experimentUrl: Function },
    emits: ['rerun'],
    render: () => h('div', { 'data-testid': 'charts' }),
  }),
  ExperimentStatusNotices: defineComponent({
    props: { statuses: { type: Array, required: true }, modelsInfo: Object },
    render() {
      return h('div', { 'data-testid': 'notices' }, String(this.statuses.length))
    },
  }),
}))

function mountView(state: Partial<typeof harness.metrics>) {
  harness.metrics = reactive({
    loading: false,
    catalogs: { catalogs: new Map(), errors: new Map() },
    metricsNames: [],
    statuses: [],
    ...state,
  })
  return mount(MetricsView, {
    global: { stubs: { teleport: { template: '<div><slot /></div>' } } },
  })
}

describe('MetricsView', () => {
  afterEach(() => {
    vi.unstubAllGlobals()
  })

  it.each([
    ['torch', 'optimizer.load_state_dict(state["optimizer"])'],
    ['keras', 'model = ckpt.load()'],
    [null, 'ckpt.path'],
  ])('copies a re-run for a %s checkpoint without other metrics', async (format, restore) => {
    const writeText = vi.fn().mockResolvedValue(undefined)
    vi.stubGlobal('navigator', { clipboard: { writeText } })
    const checkpoint = {
      step: 0,
      path: 'checkpoint',
      size: null,
      logged_ms: null,
      format,
      exists: format ? true : null,
    }
    const catalogs = new Map([['e1', { checkpoints: [checkpoint] }]])
    const view = mountView({ catalogs: { catalogs, errors: new Map() } })
    expect(view.text()).not.toContain('No metrics found')
    const panels = view.getComponent(ExperimentPanels)
    expect(panels.props('experimentUrl')!('child', 'other')).toBe(
      '/experiments/other/child/metrics',
    )
    panels.vm.$emit('rerun', checkpoint)
    await nextTick()
    expect(view.text()).toContain('Re-run from this checkpoint')
    const code = view.get('pre').text()
    expect(code).toContain('tracker.resume_from("e1", step=0)')
    expect(code).toContain(restore)
    await view.get('button[aria-label="Copy code"]').trigger('click')
    expect(writeText).toHaveBeenCalledExactlyOnceWith(code)
    view.unmount()
  })

  it('shows the status notices of the shared viewer next to the charts', () => {
    const view = mountView({ metricsNames: ['loss'], statuses: [{ modelId: 'e1' }] })

    expect(view.get('[data-testid="notices"]').text()).toBe('1')
    expect(view.find('[data-testid="charts"]').exists()).toBe(true)
    expect(view.text()).not.toContain('No metrics found')
  })

  it('says there are no metrics from the catalog, not from dynamic_params', () => {
    expect(mountView({ metricsNames: [] }).text()).toContain('No metrics found in this experiment')
    expect(mountView({ metricsNames: [], loading: true }).text()).not.toContain('No metrics found')
    expect(mountView({ metricsNames: [], catalogs: null }).text()).not.toContain('No metrics found')
  })

  it('does not say there are no metrics when the catalog could not be read', () => {
    const failed = {
      catalogs: new Map(),
      errors: new Map([['e1', { code: 'read-failed', message: 'x' }]]),
    }
    expect(mountView({ metricsNames: [], catalogs: failed }).text()).not.toContain(
      'No metrics found',
    )
  })
})
