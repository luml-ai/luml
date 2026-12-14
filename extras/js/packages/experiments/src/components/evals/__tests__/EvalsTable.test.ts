import { afterEach, beforeEach, expect, it, vi } from 'vitest'
import { enableAutoUnmount, flushPromises, mount } from '@vue/test-utils'
import { createPinia, setActivePinia } from 'pinia'
import PrimeVue from 'primevue/config'
import { nextTick } from 'vue'
import { useEvalsStore } from '@/store/evals'
import type { EvalsInfo, ExperimentSnapshotProvider } from '@/interfaces/interfaces'
import EvalsTable from '../EvalsTable.vue'
import EvalsToolbar from '../EvalsToolbar.vue'

vi.mock('primevue', async (original) => ({
  ...(await original<typeof import('primevue')>()),
  useToast: () => ({ add: vi.fn() }),
}))
const download = vi.hoisted(() => vi.fn())
vi.mock('@/helpers/files', () => ({ downloadFileFromBlob: download }))

enableAutoUnmount(afterEach)
beforeEach(() => {
  setActivePinia(createPinia())
  vi.spyOn(HTMLElement.prototype, 'clientHeight', 'get').mockReturnValue(320)
  vi.spyOn(HTMLElement.prototype, 'clientWidth', 'get').mockReturnValue(1400)
  vi.spyOn(HTMLCanvasElement.prototype, 'getContext').mockReturnValue(null)
})
afterEach(() => vi.restoreAllMocks())

const annotations = {
  feedback: [{ name: 'quality', total: 4, counts: { true: 3, false: 1 } }],
  expectations: [{ name: 'quality', total: 1, positive: 0, negative: 0, value: 'blue' }],
}
function row(id: string, modelId = 'z'): EvalsInfo {
  return {
    id,
    modelId,
    dataset_id: 'sample',
    annotations,
    inputs: { question: 'Colour?' },
    outputs: { answer: 'red' },
    refs: {},
    scores: { accuracy: 0 },
    metadata: {},
  }
}
function renderTable(data: EvalsInfo[], compare = false) {
  return mount(EvalsTable, {
    props: {
      datasetId: 'sample',
      modelsInfo: {
        z: { name: 'First', color: 'blue' },
        ...(compare
          ? { a: { name: 'Second', color: 'green' }, b: { name: 'Third', color: 'red' } }
          : {}),
      },
      data,
      columnsTree: [
        { title: 'id' },
        { title: 'modelId' },
        { title: 'inputs', children: ['inputs.question'] },
        { title: 'outputs', children: ['outputs.answer'] },
        { title: 'scores', children: ['scores.accuracy'] },
        { title: 'feedback (1)', children: ['quality'] },
        { title: 'expectation (1)', children: ['quality'] },
      ],
      annotationsSummary: annotations,
      typedColumns: [],
      filters: ['scores.accuracy >= 0'],
    },
    global: {
      plugins: [[PrimeVue, { unstyled: true }]],
      directives: { tooltip: {} },
      stubs: { EvalsToolbar: true },
    },
  })
}

function downloadedCsv(): Promise<string> {
  return new Promise((resolve) => {
    const reader = new FileReader()
    reader.onload = () => resolve(String(reader.result))
    reader.readAsText(download.mock.calls[0]![0])
  })
}

it('exports whole comparisons by first-model score, including models without the score', async () => {
  const data = [
    { ...row('a'), scores: { accuracy: 10 } },
    { ...row('b'), scores: { accuracy: 2 } },
    row('a', 'a'),
    row('b', 'a'),
    row('c', 'a'),
  ]
  useEvalsStore().setProvider({
    getAllDatasetEvals: async () => data,
  } as unknown as ExperimentSnapshotProvider)
  const wrapper = renderTable(data, true)
  await nextTick()
  await wrapper.get('th[aria-label="accuracy"] button').trigger('click')
  const toolbar = wrapper.getComponent(EvalsToolbar)
  toolbar.vm.$emit('edit', ['id', 'modelId'])
  toolbar.vm.$emit('export')
  await flushPromises()
  expect((await downloadedCsv()).trim().split('\n')).toEqual([
    'id,modelId',
    'b,z',
    'b,a',
    'a,z',
    'a,a',
    'c,a',
  ])
})

it('keeps the picker, feedback summary, search, filters and full CSV export in sync', async () => {
  const getAllDatasetEvals = vi.fn(async () => [row('e1'), row('e2')])
  useEvalsStore().setProvider({ getAllDatasetEvals } as unknown as ExperimentSnapshotProvider)
  const wrapper = renderTable([row('e1')])
  await nextTick()
  const toolbar = wrapper.getComponent(EvalsToolbar)
  expect(toolbar.props('columns')).toEqual([
    'id',
    'inputs.question',
    'outputs.answer',
    'scores.accuracy',
    'quality (feedback)',
    'quality (expectation)',
  ])
  expect(wrapper.get('tbody').text()).toContain('blue')
  expect(wrapper.get('tbody').text()).toContain('True(3)')
  await wrapper.get('th button[aria-expanded]').trigger('click')
  expect(wrapper.get('thead').text()).toContain('75%')
  expect(wrapper.get('thead').text()).toContain('25%')
  await wrapper.get('th[aria-label="accuracy"] button').trigger('click')
  expect(wrapper.emitted('sort')).toEqual([[{ sortField: 'accuracy', sortOrder: 'asc' }]])
  toolbar.vm.$emit('edit', ['id', 'scores.accuracy'])
  toolbar.vm.$emit('filters-change', ['scores.accuracy > 0'])
  toolbar.vm.$emit('update:search', 'blue')
  await nextTick()
  expect(wrapper.emitted('filters-change')).toEqual([[['scores.accuracy > 0']]])
  expect(wrapper.emitted('update:search')).toEqual([['blue']])
  expect(wrapper.findAll('thead tr')).toHaveLength(2)
  expect(wrapper.findAll('td').map((cell) => cell.text())).toEqual(['e1', '0'])
  toolbar.vm.$emit('export')
  await flushPromises()
  expect(getAllDatasetEvals).toHaveBeenCalledWith({
    dataset_id: 'sample',
    sort_by: 'accuracy',
    order: 'asc',
    search: 'blue',
    filters: ['scores.accuracy >= 0'],
  })
  expect(download).toHaveBeenCalledWith(expect.any(Blob), 'sample.csv')
  const csv = await downloadedCsv()
  expect(csv.trim()).toBe('id,scores.accuracy\ne1,0\ne2,0')
})

it('keeps only the visible identifiers pinned when scrolling to the last score', async () => {
  vi.spyOn(HTMLElement.prototype, 'clientWidth', 'get').mockReturnValue(300)
  const wrapper = renderTable([row('e1'), row('e1', 'a'), row('e1', 'b')], true)
  const toolbar = wrapper.getComponent(EvalsToolbar)
  toolbar.vm.$emit('edit', [
    'id',
    'modelId',
    'inputs.question',
    'outputs.answer',
    'scores.accuracy',
  ])
  await nextTick()
  const viewport = wrapper.get('.viewport')
  viewport.element.scrollLeft =
    parseFloat(wrapper.get('table').element.style.width) - viewport.element.clientWidth
  await viewport.trigger('scroll')
  expect(wrapper.find('th[aria-label="question"]').exists()).toBe(false)
  expect(wrapper.findAll('td.pinned').map((cell) => cell.text())).toEqual([
    'e1',
    'First',
    'Second',
    'Third',
  ])
  expect(wrapper.get('th[aria-label="accuracy"]').classes()).not.toContain('pinned')
  toolbar.vm.$emit('edit', ['id', 'inputs.question', 'scores.accuracy'])
  await nextTick()
  expect(wrapper.findAll('td.pinned').map((cell) => cell.text())).toEqual(['e1'])
})

it('spans interleaved model rows, opens their traces and requests score sorting both ways', async () => {
  const data = [row('e1', 'a'), row('e2'), row('e1'), row('e1', 'b')]
  const wrapper = renderTable(data, true)
  await nextTick()
  const rows = wrapper.findAll('tbody tr')
  expect(rows[0]!.get('td').attributes('rowspan')).toBe('3')
  expect(rows[0]!.text()).toContain('First')
  expect(rows[1]!.get('td').text()).toBe('Second')
  expect(rows[2]!.get('td').text()).toBe('Third')
  expect(wrapper.findAll('tbody button').map((button) => button.text())).toEqual(['e1', 'e2'])
  await rows[0]!.get('button').trigger('click')
  expect(useEvalsStore().currentEvalData).toEqual(data.filter((item) => item.id === 'e1'))
  const header = wrapper.get('th[aria-label="accuracy"]')
  await header.get('button').trigger('click')
  expect(header.attributes('aria-sort')).toBe('ascending')
  await header.get('button').trigger('click')
  expect(wrapper.emitted('sort')).toEqual([
    [{ sortField: 'accuracy', sortOrder: 'asc' }],
    [{ sortField: 'accuracy', sortOrder: 'desc' }],
  ])
})

it('keeps absent ids separate and never opens traces for them', async () => {
  const wrapper = renderTable([row(''), row('', 'a'), row('__no_id_real')], true)
  await nextTick()
  expect(wrapper.findAll('tbody button').map((button) => button.text())).toEqual(['__no_id_real'])
  expect(wrapper.find('td[rowspan="2"]').exists()).toBe(false)
  await wrapper.setProps({ data: [] })
  expect(wrapper.text()).toContain('No evals found')
  expect(wrapper.emitted('get-next-page')).toBeUndefined()
})

it('requests the next page only once when scrolling to the last group', async () => {
  const data = Array.from({ length: 20 }, (_, i) => [row(String(i)), row(String(i), 'a')]).flat()
  const wrapper = renderTable(data, true)
  await nextTick()
  expect(wrapper.emitted('get-next-page')).toBeUndefined()
  const viewport = wrapper.get('.viewport')
  viewport.element.scrollTop = data.length * 44 - 320
  await viewport.trigger('scroll')
  await viewport.trigger('scroll')
  expect(wrapper.emitted('get-next-page')).toEqual([[]])
})
