import { afterEach, beforeEach, expect, it, vi } from 'vitest'
import { mount, type VueWrapper } from '@vue/test-utils'
import { ref } from 'vue'
import { createPinia } from 'pinia'
import PrimeVue from 'primevue/config'
import ToastService from 'primevue/toastservice'
import DistributionPanel from '../DistributionPanel.vue'
import { PanelProviderKey } from '@/hooks/usePanelProvider'
import { ThemeKey } from '@/lib/theme/ThemeProvider'
import type { ExperimentSnapshotProvider } from '@/interfaces/interfaces'
import { createPlotlyMock, settle } from './helpers/plotlyMock'

const plotlyMock = vi.hoisted(() => ({ current: null as unknown }))

vi.mock('@/services/PlotlyService', () => ({
  plotlyService: { getPlotly: vi.fn(async () => plotlyMock.current), preload: vi.fn() },
}))

const KEY = 'luml.experiments.distributions.ownAxes'
const mounted: VueWrapper[] = []

beforeEach(() => {
  plotlyMock.current = createPlotlyMock().plotly
  localStorage.removeItem(KEY)
})

afterEach(() => {
  mounted.splice(0).forEach((wrapper) => wrapper.unmount())
  localStorage.removeItem(KEY)
})

function panel(name: string) {
  const point = { step: 0, min: -1, max: 1, counts: [1, 1], nan_count: 0, inf_count: 0 }
  const provider = {
    getDistributionPoints: async (_: string, ids: string[]) =>
      ids.map((modelId) => ({ ok: true, modelId, value: [{ ...point, logged_ms: null }] })),
  } as unknown as ExperimentSnapshotProvider
  const wrapper = mount(DistributionPanel, {
    props: {
      name,
      inline: true,
      modelIds: ['a', 'b'],
      modelsInfo: { a: { name: 'A', color: '#111111' }, b: { name: 'B', color: '#222222' } },
    },
    global: {
      plugins: [createPinia(), [PrimeVue, { unstyled: true }], ToastService],
      provide: { [PanelProviderKey as symbol]: provider, [ThemeKey as symbol]: ref('light') },
    },
  })
  mounted.push(wrapper)
  return wrapper
}

const own = (wrapper: VueWrapper) => wrapper.find('.axes').text().includes('its own range')

it('keeps the value axis choice of one panel apart from the other panels', async () => {
  const first = panel('weights/a')
  const second = panel('weights/b')
  await settle()
  expect([own(first), own(second)]).toEqual([false, false])

  await first
    .findAll('.axes button')
    .find((button) => button.text() === 'Own')!
    .trigger('click')
  await settle()
  expect([own(first), own(second)]).toEqual([true, false])
  expect(JSON.parse(localStorage.getItem(KEY)!)).toEqual({ 'weights/a': true })

  // The same panel opened again remembers it; another one does not take it over.
  const again = panel('weights/a')
  const other = panel('weights/c')
  await settle()
  expect([own(again), own(other)]).toEqual([true, false])
})
