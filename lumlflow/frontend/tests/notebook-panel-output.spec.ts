import { afterEach, beforeEach, expect, it, vi } from 'vitest'
import { flushPromises, mount, type VueWrapper } from '@vue/test-utils'
import { createPinia, setActivePinia } from 'pinia'
import ToastService from 'primevue/toastservice'
import type {
  AssetTracker,
  CellSummary,
  PreviewBlock,
} from '@/api/slices/workspace/workspace.interface'
import type { CellTabContent } from '@/composables/useCellTabs'
import { useFlowStore } from '@/store/flow'
import CellOutputTabContent from '@/components/notebooks/cell/preview/CellOutputTabContent.vue'
import { settle } from './fakes'

const { api, plot, downloadImage } = vi.hoisted(() => ({
  api: {
    getExperimentMetricCatalog: vi.fn(),
    getRunStatus: vi.fn(),
    getExperiment: vi.fn(),
    getMediaItems: vi.fn(),
    getDistributionPoints: vi.fn(),
    getAttachmentContent: vi.fn(),
  },
  plot: vi.fn((element) => {
    element.on = vi.fn()
  }),
  downloadImage: vi.fn(),
}))
vi.mock('@/api/api.service', () => ({ apiService: api }))
vi.mock('plotly.js-cartesian-dist-min', () => ({
  default: { react: plot, purge: vi.fn(), downloadImage },
}))

const tracker: AssetTracker = {
  id: 'exp',
  store: 'local',
  state: 'ok',
  group_id: 'g1',
  group: 'training',
  tags: [],
  url: null,
  sentence: '',
  recorded_step: 2,
}
const ref = { experiment_id: tracker.id, store: tracker.store }
const media = { key: 'samples/image', position: 2, kind: 'image' }
const distribution = { key: 'weights/layer', position: 1 }
const catalog = { media: [media], distributions: [distribution] }
const blocks: PreviewBlock[] = [
  { block: 'kv', entries: { checkpoint: 'saved' } },
  { ...ref, block: 'distribution', key: distribution.key },
  { ...ref, block: 'media', key: media.key },
]
const saved = { status: 'ready', tracker, blocks, truncated: false } as const
const item = (step: number) => ({ step, item: 'test', file_path: '_media/panels/' + step + '.png' })
const point = (step: number) => ({
  step,
  min: 0,
  max: 1,
  counts: [1, 2],
  nan_count: 0,
  inf_count: 0,
})
let wrapper: VueWrapper
let flow: ReturnType<typeof useFlowStore>
function open(content: CellTabContent) {
  wrapper = mount(CellOutputTabContent, {
    props: { content, slug: 'train', output: 'run' },
    global: { plugins: [ToastService], stubs: { teleport: true } },
  })
  flow = useFlowStore()
}
beforeEach(() => {
  setActivePinia(createPinia())
  api.getExperimentMetricCatalog.mockResolvedValue(catalog)
  api.getExperiment.mockResolvedValue({ group_id: tracker.group_id })
  api.getRunStatus.mockResolvedValue({ status: 'active', running: true })
  api.getMediaItems.mockResolvedValue([item(1), item(10001)])
  api.getDistributionPoints.mockResolvedValue([point(1), point(10001)])
  api.getAttachmentContent.mockResolvedValue(new Blob(['image']))
})
afterEach(() => {
  wrapper.unmount()
  localStorage.clear()
  sessionStorage.clear()
  vi.useRealTimers()
  vi.clearAllMocks()
})

it('reads all steps beside saved blocks and exports distributions without layout controls', async () => {
  open(saved)
  await flushPromises()
  await settle()
  expect(wrapper.text()).toContain('saved')
  expect(wrapper.text().indexOf(distribution.key)).toBeLessThan(wrapper.text().indexOf(media.key))
  expect(api.getMediaItems).toHaveBeenCalledWith('exp', media.key, expect.any(AbortSignal))
  expect(api.getAttachmentContent).toHaveBeenCalledWith('exp', { file_path: item(10001).file_path })
  expect(api.getDistributionPoints).toHaveBeenCalledWith(
    'exp',
    distribution.key,
    expect.any(AbortSignal),
  )
  expect(wrapper.text()).toContain('Click a step to see its histogram')
  expect(wrapper.text()).not.toContain('Smoothing')
  expect(wrapper.find('[aria-label="Maximize"]').exists()).toBe(false)
  expect(wrapper.findAll('[aria-label="Panel menu"]')).toHaveLength(1)
  await wrapper.get('[aria-label="Panel menu"]').trigger('click')
  await settle()
  const items = wrapper.findAll('[role="menuitem"] a')
  expect(items.map((item) => item.text())).toEqual(['Export PNG', 'Export SVG', 'Export CSV'])
  await items[1]!.trigger('click')
  await flushPromises()
  expect(downloadImage).toHaveBeenCalledWith(
    expect.objectContaining({ data: [expect.objectContaining({ type: 'heatmap' })] }),
    expect.objectContaining({ format: 'svg' }),
  )
  wrapper.getComponent({ name: 'SelectButton' }).vm.$emit('update:modelValue', 'grid')
  await settle()
  expect(wrapper.text()).toContain('10001')
  expect(JSON.parse(localStorage.getItem('luml.experiments.view.g1')!).media[media.key].view).toBe(
    'grid',
  )
  expect(api.getMediaItems).toHaveBeenCalledTimes(1)
})

function expectDeletedPanels() {
  const sections = wrapper.findAll('section')
  for (const key of [media.key, distribution.key]) {
    const panel = sections.find((section) => section.text().includes(key))
    expect(panel?.text()).toContain('Not available: the experiment this was logged to was deleted.')
  }
  expect(wrapper.text()).not.toContain('10001')
  expect(wrapper.text()).not.toContain('Click a step to see its histogram')
}

it('replaces saved panels deleted while the notebook was disconnected', async () => {
  open(saved)
  await settle()
  expect(wrapper.text()).toContain('10001')
  api.getExperimentMetricCatalog.mockRejectedValueOnce({
    isAxiosError: true,
    response: { status: 404 },
  })
  flow.receiveLiveFrame({
    channel: 'journal',
    type: 'caught_up',
    flow: 'training',
    step: 1,
    running: [],
  })
  await settle()
  expectDeletedPanels()
  expect(wrapper.text()).toContain('saved')
})

it('stops polling and retains both titles when a first live run is deleted', async () => {
  vi.useFakeTimers()
  open({ status: 'error', message: 'No saved output' })
  flow.cells = [{ slug: 'train', kinds: { run: 'experiment' } } as unknown as CellSummary]
  flow.receiveLiveFrame({
    channel: 'journal',
    type: 'caught_up',
    flow: 'training',
    step: 1,
    running: [{ slug: 'train', run_id: 'r1', ...ref }],
  })
  await settle()
  expect(wrapper.text()).toContain('10001')
  api.getRunStatus.mockRejectedValueOnce(new Error('offline'))
  await vi.advanceTimersByTimeAsync(5000)
  expect(wrapper.text()).toContain('10001')
  api.getRunStatus.mockRejectedValueOnce({ isAxiosError: true, response: { status: 404 } })
  await vi.advanceTimersByTimeAsync(5000)
  expectDeletedPanels()
  api.getRunStatus.mockClear()
  await vi.advanceTimersByTimeAsync(10000)
  expect(api.getRunStatus).not.toHaveBeenCalled()
})

it('keeps both panel titles and the copied values after deletion', async () => {
  open({ ...saved, tracker: { ...tracker, state: 'missing' } })
  await settle()
  expect(wrapper.text()).toContain('saved')
  expectDeletedPanels()
  expect(api.getExperimentMetricCatalog).not.toHaveBeenCalled()
  expect(api.getMediaItems).not.toHaveBeenCalled()
  expect(api.getDistributionPoints).not.toHaveBeenCalled()
})

it('keeps old previews as copies and distinguishes failed reads from a deleted experiment', async () => {
  open({ ...saved, blocks: blocks.slice(0, 1) })
  await settle()
  expect(api.getExperimentMetricCatalog).not.toHaveBeenCalled()
  api.getExperimentMetricCatalog.mockRejectedValueOnce(new Error('offline'))
  await wrapper.setProps({ content: saved })
  await settle()
  expect(wrapper.text()).toContain('Data could not be loaded.')
  expect(wrapper.text()).not.toContain('deleted')
  api.getExperimentMetricCatalog.mockRejectedValueOnce({
    isAxiosError: true,
    response: { status: 404 },
  })
  flow.experimentRemovals.train = 1
  await settle()
  expect(
    wrapper.text().split('Not available: the experiment this was logged to was deleted.'),
  ).toHaveLength(3)
})

it('shows a first run before materialization, pauses on a stale heartbeat and discovers new panels', async () => {
  vi.useFakeTimers()
  open({ status: 'error', message: 'No saved output' })
  flow.cells = [
    { slug: 'train', kinds: { run: 'experiment', data: 'dataset' } } as unknown as CellSummary,
  ]
  const frame = {
    channel: 'journal',
    type: 'kernel',
    flow: 'training',
    step: 1,
    slug: 'train',
    run_id: 'r1',
  } as const
  flow.receiveLiveFrame({ ...frame, event: 'started' })
  api.getExperimentMetricCatalog.mockResolvedValueOnce({ media: [media] })
  flow.receiveLiveFrame({ ...frame, event: 'experiment_started', ...ref })
  await settle()
  expect(wrapper.text()).toContain('10001')
  expect(wrapper.text()).not.toContain(distribution.key)
  api.getRunStatus.mockResolvedValueOnce({ status: 'active', running: false })
  await vi.advanceTimersByTimeAsync(5000)
  expect(api.getExperimentMetricCatalog).toHaveBeenCalledTimes(1)
  api.getMediaItems.mockResolvedValue([item(1), item(10001), item(20002)])
  await vi.advanceTimersByTimeAsync(5000)
  expect(wrapper.text()).toContain('20002')
  expect(wrapper.text()).toContain(distribution.key)
  expect(api.getDistributionPoints).toHaveBeenCalledTimes(1)
  flow.receiveLiveFrame({ ...frame, event: 'materialized' })
  await wrapper.setProps({ content: saved })
  await settle()
  expect(wrapper.text()).toContain('saved')
  await vi.advanceTimersByTimeAsync(10000)
  expect(api.getRunStatus).toHaveBeenCalledTimes(3)
})

it('resumes a running experiment on reconnect and discards late reads after switching outputs', async () => {
  open({ status: 'error', message: 'No saved output' })
  flow.cells = [
    { slug: 'train', kinds: { run: 'experiment', data: 'dataset' } } as unknown as CellSummary,
  ]
  let finish!: (value: typeof catalog) => void
  api.getExperimentMetricCatalog.mockReturnValueOnce(
    new Promise((resolve) => {
      finish = resolve
    }),
  )
  flow.receiveLiveFrame({
    channel: 'journal',
    type: 'caught_up',
    flow: 'training',
    step: 1,
    running: [{ slug: 'train', run_id: 'r1', ...ref }],
  })
  await settle()
  expect(api.getExperimentMetricCatalog).toHaveBeenCalledOnce()
  await wrapper.setProps({ output: 'data' })
  finish(catalog)
  await settle()
  expect(wrapper.text()).toContain('No saved output')
  expect(api.getMediaItems).not.toHaveBeenCalled()
  await wrapper.setProps({ output: 'run' })
  await settle()
  expect(wrapper.text()).toContain(media.key)
  expect(api.getMediaItems).toHaveBeenCalledOnce()
})

it('links the media sliders without carrying samples over missing steps', async () => {
  const audio = { key: 'samples/audio', kind: 'audio', position: 3 }
  api.getExperimentMetricCatalog.mockResolvedValueOnce({ media: [media, audio] })
  api.getMediaItems.mockImplementation(async (_, key) =>
    key === media.key ? [item(10)] : [item(20)],
  )
  open({
    ...saved,
    blocks: [
      { ...ref, block: 'media', key: media.key },
      { ...ref, block: 'media', key: audio.key },
    ],
  })
  await settle()
  const sections = wrapper.findAll('section')
  expect(sections[0]!.text()).toContain('Not logged at step 20')
  expect(sections[1]!.text()).not.toContain('Not logged')
  wrapper.getComponent({ name: 'Slider' }).vm.$emit('update:modelValue', 0)
  await settle()
  expect(sections[0]!.text()).not.toContain('Not logged')
  expect(sections[1]!.text()).toContain('Not logged at step 10')
})
