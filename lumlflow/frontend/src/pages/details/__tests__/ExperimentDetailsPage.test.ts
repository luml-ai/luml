import { flushPromises, mount } from '@vue/test-utils'
import { defineComponent, h } from 'vue'
import { createMemoryHistory, createRouter, RouterView } from 'vue-router'
import { afterEach, beforeEach, describe, expect, it, vi } from 'vitest'
import ExperimentDetailsPage from '../ExperimentDetailsPage.vue'

const harness = vi.hoisted(() => ({
  experiment: null as { id: string; name: string; status: string } | null,
  status: vi.fn(),
  refresh: vi.fn().mockResolvedValue(new Map()),
  fetchExperiment: vi.fn(),
  resetExperiment: vi.fn(),
  resetProvider: vi.fn(),
  toastAdd: vi.fn(),
}))

vi.mock('@/api/api.service', () => ({ apiService: { getRunStatus: harness.status } }))
vi.mock('@/store/experiment', () => ({
  useExperimentStore: () => ({
    experiment: harness.experiment,
    fetchExperiment: harness.fetchExperiment,
    resetExperiment: harness.resetExperiment,
  }),
}))
vi.mock('@/store/theme', () => ({
  useThemeStore: () => ({ theme: 'light' }),
}))
vi.mock('@/hooks/useExperimentProvider', async () => {
  const { ref } = await import('vue')
  return {
    useExperimentProvider: () => ({
      provider: ref(null),
      createProvider: vi.fn(),
      resetProvider: harness.resetProvider,
    }),
  }
})
vi.mock('primevue', () => ({
  useToast: () => ({ add: harness.toastAdd }),
  Skeleton: { render: () => null },
  Tag: { props: ['value'], template: '<span>{{ value }}</span>' },
  Button: { props: ['label'], template: '<a>{{ label }}</a>' },
  Message: { template: '<div><slot /></div>' },
}))
vi.mock('@luml/experiments', () => ({
  useEvalsStore: () => ({ resetProvider: vi.fn() }),
  useDynamicMetricsStore: () => ({ catalogs: {}, refresh: harness.refresh }),
  useAnnotationsStore: () => ({ allowEdit: vi.fn() }),
  provideTheme: vi.fn(),
  TracesDialog: { render: () => null },
  TraceDialog: { render: () => null },
}))
vi.mock('@/components/experiments/details/DetailsBreadcrumbs.vue', () => ({
  default: { render: () => null },
}))
vi.mock('@/components/experiments/details/DetailsTabs.vue', () => ({
  default: { render: () => null },
}))
vi.mock('@/components/experiments/details/RefreshButton.vue', () => ({
  default: { render: () => null },
}))

describe('ExperimentDetailsPage', () => {
  let wrapper: ReturnType<typeof mount> | undefined

  async function mountPage(path = '/details/first/overview', routed = true) {
    const router = createRouter({
      history: createMemoryHistory(),
      routes: [
        {
          path: '/details/:experimentId?/:tab?',
          name: 'experiment-metrics',
          component: ExperimentDetailsPage,
        },
        { path: '/home', component: { render: () => h('div', 'home') } },
      ],
    })
    await router.push(path)
    await router.isReady()
    wrapper = mount(
      routed ? defineComponent({ render: () => h(RouterView) }) : ExperimentDetailsPage,
      {
        global: { plugins: [router] },
      },
    )
    await flushPromises()
    return router
  }

  beforeEach(() => {
    vi.clearAllMocks()
    harness.fetchExperiment
      .mockReset()
      .mockImplementation((id: string | undefined) =>
        id ? Promise.resolve() : Promise.reject(new Error('Experiment not found')),
      )
  })

  afterEach(() => {
    wrapper?.unmount()
    harness.experiment = null
    vi.useRealTimers()
  })

  it('pauses stale panels, recovers after a disconnect and reads the final flush', async () => {
    vi.useFakeTimers()
    harness.experiment = { id: 'first', name: 'Run', status: 'active' }
    const live = { status: 'active', running: true, last_step: 0 }
    const heavy = { ...live, per_day: '9 GB', distribution_size: '3.1 GB', layers: 212 }
    harness.status
      .mockResolvedValueOnce(heavy)
      .mockResolvedValueOnce({ status: 'active', running: false })
      .mockRejectedValueOnce(new Error('Offline'))
      .mockResolvedValueOnce({ ...live, last_step: 400 })
      .mockResolvedValueOnce({ status: 'completed', running: false, logged_size: '27 GB' })

    await mountPage('/details/first/metrics')
    expect(wrapper!.text()).toContain('Running')
    expect(wrapper!.text()).toContain('Step 0 · panels update as new steps arrive')
    expect(wrapper!.text()).toContain('growing by about 9 GB a day')
    expect(wrapper!.text()).toContain('212 layers')
    expect(wrapper!.text()).toContain('3.1 GB')
    expect(wrapper!.get('a').attributes('href')).toContain('#how-to-log-less')
    await vi.advanceTimersByTimeAsync(10000)
    expect(wrapper!.text()).toContain('Not responding')
    expect(wrapper!.text()).not.toContain('Running')
    expect(wrapper!.text()).not.toContain('growing')
    expect(harness.refresh).not.toHaveBeenCalled()

    await vi.advanceTimersByTimeAsync(5000)
    expect(wrapper!.text()).toContain('Running')
    expect(wrapper!.text()).toContain('Step 400')
    expect(wrapper!.text()).not.toContain('growing')
    expect(harness.refresh).toHaveBeenCalledExactlyOnceWith(['first'])

    await vi.advanceTimersByTimeAsync(20000)
    expect(wrapper!.text()).toContain('27 GB logged')
    expect(wrapper!.text()).not.toContain('Running')
    expect(harness.refresh).toHaveBeenCalledTimes(2)
    expect(harness.status).toHaveBeenCalledTimes(5)
  })

  it('loads the initial experiment and reloads when its route id changes', async () => {
    const router = await mountPage()
    expect(harness.fetchExperiment).toHaveBeenCalledExactlyOnceWith('first')

    await router.push('/details/second/overview')
    await flushPromises()

    expect(harness.fetchExperiment).toHaveBeenCalledTimes(2)
    expect(harness.fetchExperiment).toHaveBeenLastCalledWith('second')
    expect(harness.toastAdd).not.toHaveBeenCalled()
  })

  it('does not reload when switching tabs for the same experiment', async () => {
    const router = await mountPage()

    await router.push('/details/first/metrics')
    await flushPromises()

    expect(harness.fetchExperiment).toHaveBeenCalledExactlyOnceWith('first')
  })

  it('does not fetch a missing id or show an error when leaving the details page', async () => {
    const router = await mountPage()

    await router.push('/home')
    await flushPromises()

    expect(wrapper?.text()).toBe('home')
    expect(harness.fetchExperiment).toHaveBeenCalledExactlyOnceWith('first')
    expect(harness.toastAdd).not.toHaveBeenCalled()
    expect(harness.resetExperiment).toHaveBeenCalledOnce()
    expect(harness.resetProvider).toHaveBeenCalledOnce()
  })

  it('does not fetch if the route loses its experiment id before the page unmounts', async () => {
    const router = await mountPage('/details/first/overview', false)

    await router.push('/home')
    await flushPromises()

    expect(harness.fetchExperiment).toHaveBeenCalledExactlyOnceWith('first')
    expect(harness.toastAdd).not.toHaveBeenCalled()
  })

  it.each(['/details', '/home'])('does not fetch a missing initial id at %s', async (path) => {
    await mountPage(path, false)

    expect(harness.fetchExperiment).not.toHaveBeenCalled()
    expect(harness.toastAdd).not.toHaveBeenCalled()
  })

  it('stops fetching after unmount', async () => {
    const router = await mountPage()
    wrapper?.unmount()
    wrapper = undefined

    await router.push('/details/second/overview')
    await flushPromises()

    expect(harness.fetchExperiment).toHaveBeenCalledExactlyOnceWith('first')
  })

  it('reports failures for valid ids and retries when the experiment changes', async () => {
    harness.fetchExperiment.mockRejectedValueOnce(new Error('Load failed'))
    const router = await mountPage()
    expect(harness.toastAdd).toHaveBeenCalledExactlyOnceWith(
      expect.objectContaining({ severity: 'error', detail: 'Load failed' }),
    )

    await router.push('/details/second/overview')
    await flushPromises()

    expect(harness.fetchExperiment).toHaveBeenLastCalledWith('second')
    expect(harness.toastAdd).toHaveBeenCalledOnce()
  })
})
