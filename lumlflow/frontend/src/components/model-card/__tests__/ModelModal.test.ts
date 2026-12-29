import { flushPromises, mount } from '@vue/test-utils'
import { createPinia, setActivePinia } from 'pinia'
import { afterEach, beforeEach, expect, it, vi } from 'vitest'
import { createMemoryHistory, createRouter } from 'vue-router'
import ModelModal from '../ModelModal.vue'
import { ROUTE_NAMES } from '@/router/router.const'
import { useModelCardStore } from '@/store/model-card'

const { apiService, token } = vi.hoisted(() => ({
  apiService: { getModel: vi.fn(), getModelCard: vi.fn(), getModelGraph: vi.fn() },
  token: { value: 'key' as string | null },
}))
vi.mock('@/api/api.service', () => ({ apiService }))
vi.mock('@/api/streams/flow', () => ({ streamToken: () => token.value }))
vi.mock('@luml/lui', async (importOriginal) => ({
  ...(await importOriginal<typeof import('@luml/lui')>()),
  useToast: () => ({ add: vi.fn() }),
}))
vi.mock('../model-card.utils', () => ({
  extractHtmlFromModelCardZip: vi.fn().mockResolvedValue('<html/>'),
  createHtmlBlobUrl: () => 'about:blank',
}))
vi.mock('@luml/experiments', () => ({
  ModelWeights: {
    name: 'ModelWeights',
    props: ['summary', 'graph', 'initialView'],
    template: '<div />',
  },
}))

const file = '/store/exp/models/m/net.luml'
const graph = { nodes: [{ id: 'x', type: 'input' }], edges: [] }
let wrapper: ReturnType<typeof mount>

async function open(model: object, card = true) {
  apiService.getModel.mockResolvedValue({ id: 'm', name: 'net', ...model })
  if (card) apiService.getModelCard.mockResolvedValue(new ArrayBuffer(0))
  else apiService.getModelCard.mockRejectedValue(new Error('no card'))
  const router = createRouter({
    history: createMemoryHistory(),
    routes: [
      { path: '/', component: { template: '<div />' } },
      {
        path: '/workspaces',
        name: ROUTE_NAMES.WORKSPACES,
        component: { template: '<div />' },
      },
    ],
  })
  wrapper = mount(ModelModal, {
    global: {
      plugins: [router],
      stubs: { teleport: { template: '<div><slot /></div>' }, transition: false },
    },
  })
  const store = useModelCardStore()
  await store.showModelCard('m')
  await flushPromises()
  return { router, store }
}
const tabs = () => wrapper.findAll('[role="tab"]').map((tab) => tab.text())
const weights = () => wrapper.findComponent({ name: 'ModelWeights' })

beforeEach(() => {
  setActivePinia(createPinia())
  vi.clearAllMocks()
  token.value = 'key'
  apiService.getModelGraph.mockResolvedValue({ model_graph: graph, weights_summary: null })
})
afterEach(() => wrapper.unmount())

it('opens on the card and loads the graph only when its tab is chosen', async () => {
  await open({ has_graph: true, file_path: file })
  expect(tabs()).toEqual(['Model card', 'Graph'])
  expect(wrapper.find('iframe').exists()).toBe(true)
  expect(apiService.getModelGraph).not.toHaveBeenCalled()
  await wrapper.findAll('[role="tab"]')[1]!.trigger('mousedown')
  await flushPromises()
  expect(wrapper.find('iframe').exists()).toBe(false)
  expect(weights().props()).toEqual({ graph, summary: { layers: [] }, initialView: 'Graph' })
  await wrapper.findAll('[role="tab"]')[0]!.trigger('mousedown')
  await wrapper.findAll('[role="tab"]')[1]!.trigger('mousedown')
  expect(apiService.getModelGraph).toHaveBeenCalledTimes(1)
})

it('opens on the graph when the model has no card', async () => {
  await open({ has_graph: true, file_path: file }, false)
  expect(tabs()).toEqual(['Graph'])
  expect(weights().exists()).toBe(true)
})

it('shows no tabs for a model without a graph', async () => {
  await open({ has_graph: false, file_path: null })
  expect(tabs()).toEqual([])
  expect(wrapper.find('iframe').exists()).toBe(true)
  wrapper.unmount()
  await open({ has_graph: false, file_path: null }, false)
  expect(wrapper.text()).toContain('No model card available')
  expect(apiService.getModelGraph).not.toHaveBeenCalled()
})

it('reports a failed graph request and retries it', async () => {
  apiService.getModelGraph.mockRejectedValueOnce(new Error('gone'))
  await open({ has_graph: true, file_path: null }, false)
  expect(wrapper.get('[role="alert"]').text()).toContain('gone')
  await wrapper.get('[role="alert"] button').trigger('click')
  await flushPromises()
  expect(wrapper.find('[role="alert"]').exists()).toBe(false)
  expect(weights().exists()).toBe(true)
})

it('opens the model file in the file viewer and closes the dialog', async () => {
  const { router, store } = await open({ has_graph: false, file_path: file })
  const link = wrapper.get('a')
  expect(link.text()).toBe('Open this model in file viewer')
  await link.trigger('click')
  await flushPromises()
  expect(router.currentRoute.value.name).toBe(ROUTE_NAMES.WORKSPACES)
  expect(router.currentRoute.value.query).toEqual({ directory: '/store/exp/models/m', file })
  expect(store.dialogVisible).toBe(false)
})

it('hides the file viewer link without a viewable file or the workspace key', async () => {
  await open({ has_graph: true, file_path: null })
  expect(wrapper.find('a').exists()).toBe(false)
  wrapper.unmount()
  token.value = null
  await open({ has_graph: true, file_path: file })
  expect(wrapper.find('a').exists()).toBe(false)
})

it('ignores the answers of a model whose dialog was replaced', async () => {
  const { store } = await open({ has_graph: true, file_path: file })
  let answer!: (value: object) => void
  apiService.getModelGraph.mockReturnValueOnce(new Promise((resolve) => (answer = resolve)))
  store.selectTab('graph')
  store.hideModelCard()
  answer({ model_graph: graph, weights_summary: null })
  await flushPromises()
  expect(store.modelGraph).toBeNull()
})
