import { afterEach, beforeEach, expect, it, vi } from 'vitest'
import { enableAutoUnmount, flushPromises, mount } from '@vue/test-utils'
import { createApp } from 'vue'
import { createPinia } from 'pinia'
import { stubVirtualViewport } from '../../../../../../tests/virtualViewport'
import { LuiSelect, LuiServices } from '@luml/lui'
import { useEvalsStore } from '@/store/evals'
import { INITIAL_PARAMS } from '@/store/evals/evals.data'
import { ExperimentSnapshotApiProvider } from '@/providers/ExperimentSnapshotApiProvider'
import type { ApiServiceInterface } from '@/providers/ExperimentSnapshotApiProvider.interface'
import { downloadFileFromBlob } from '@/helpers/files'
import EvalsTable from '../EvalsTable.vue'
import TracesDialog from '../traces/TracesDialog.vue'
import EvalField from '../traces/EvalField.vue'

vi.mock('@/helpers/files', () => ({ downloadFileFromBlob: vi.fn() }))

enableAutoUnmount(afterEach)

const modelsInfo = { a: { name: 'First', color: 'blue' }, b: { name: 'Second', color: 'red' } }
const image = { _media: { kind: 'image', file_path: '_media/evals/mel.png', size: 5 } }
const sample = {
  id: 'eval-1',
  dataset_id: 'speech',
  inputs: {
    path: 'voice.wav',
    voice: { _media: { kind: 'audio', file_path: '_media/evals/voice.wav', size: 6 } },
  },
  outputs: { mel: image },
  refs: { clip: { _media: { kind: 'video', file_path: '_media/evals/clip.mp4', size: 7 } } },
  scores: null,
  annotations: null,
  trace_ids: [],
}
const read = vi.fn(
  async (id: string, { file_path }: { file_path: string }) => new Blob([id + file_path]),
)
const global = {
  plugins: [LuiServices],
  directives: { tooltip: () => {} },
  stubs: {
    TraceDrawer: { template: '<div><slot /></div>' },
    LuiDialog: { props: ['header'], template: '<section>{{header}}<slot/></section>' },
    TableFilter: true,
    TableEditColumns: true,
    EvalsScoresSingle: true,
  },
}

beforeEach(async () => {
  stubVirtualViewport()
  createApp({}).use(LuiServices).use(createPinia())
  vi.stubGlobal('matchMedia', () => ({
    matches: false,
    addEventListener: vi.fn(),
    removeEventListener: vi.fn(),
  }))
  vi.spyOn(URL, 'createObjectURL').mockReturnValue('blob:media')
  vi.spyOn(URL, 'revokeObjectURL').mockImplementation(() => {})
  const service = {
    getBatchExperimentEvals: async () => ({
      items: Object.keys(modelsInfo).map((experiment_id) => ({ ...sample, experiment_id })),
      cursor: null,
    }),
    getAllExperimentEvals: async () => [sample],
    getEvalById: async () => sample,
    getEvalAnnotations: async () => [],
    getAttachmentContent: read,
  }
  const provider = new ExperimentSnapshotApiProvider(service as unknown as ApiServiceInterface)
  await provider.init({
    artifacts: Object.keys(modelsInfo).map((id) => ({ id, staticParams: {}, dynamicMetrics: [] })),
  })
  useEvalsStore().setProvider(provider)
})

afterEach(() => {
  vi.restoreAllMocks()
  vi.unstubAllGlobals()
})

async function mountTable() {
  const data = await useEvalsStore().getProvider.getNextEvalsByDatasetId({
    ...INITIAL_PARAMS,
    dataset_id: 'speech',
  })
  const table = mount(EvalsTable, {
    props: {
      data,
      modelsInfo,
      datasetId: 'speech',
      typedColumns: [],
      filters: [],
      annotationsSummary: { feedback: [], expectations: [] },
      columnsTree: [
        { title: 'id' },
        { title: 'modelId' },
        { title: 'inputs', children: ['inputs.path', 'inputs.voice'] },
        { title: 'outputs', children: ['outputs.mel'] },
        { title: 'refs', children: ['refs.clip'] },
      ],
    },
    global,
  })
  await flushPromises()
  return table
}

it('reads each experiment separately and opens images and videos with sample downloads', async () => {
  const table = await mountTable()
  expect(table.text()).toContain('voice.wav')
  expect(table.findAll('audio[controls]')).toHaveLength(2)
  expect(table.findAll('img')).toHaveLength(2)
  expect(read).toHaveBeenCalledTimes(4)
  for (const id of ['a', 'b']) {
    expect(read).toHaveBeenCalledWith(id, { file_path: '_media/evals/mel.png' })
    expect(read).toHaveBeenCalledWith(id, { file_path: '_media/evals/voice.wav' })
  }
  const buttons = table.findAll('[aria-label="Open preview"]')
  await buttons[0]!.trigger('click')
  expect(table.text()).toContain('eval-1 · outputs.mel')
  await table.get('.preview button').trigger('click')
  expect(downloadFileFromBlob).toHaveBeenCalledWith(expect.any(Blob), 'eval-1_mel.png')
  await buttons[3]!.trigger('click')
  await flushPromises()
  expect(read).toHaveBeenLastCalledWith('b', { file_path: '_media/evals/clip.mp4' })
  expect(table.text()).toContain('eval-1 · refs.clip')
  expect(table.text()).toContain('eval-1_clip.mp4')
  expect(table.find('video[controls]').exists()).toBe(true)
})

it('exports media content for every media cell while keeping path strings intact', async () => {
  const table = await mountTable()
  await table
    .findAll('button')
    .find((button) => button.text() === 'Export CSV')!
    .trigger('click')
  await flushPromises()
  const [blob, name] = vi.mocked(downloadFileFromBlob).mock.calls[0]!
  expect(name).toBe('speech.csv')
  const csv = await new Promise<string>((resolve) => {
    const reader = new FileReader()
    reader.onload = () => resolve(String(reader.result))
    reader.readAsText(blob)
  })
  expect(csv.trim().split('\n')).toEqual([
    'id,modelId,inputs.path,inputs.voice,outputs.mel,refs.clip',
    'eval-1,a,voice.wav,media content,media content,media content',
    'eval-1,b,voice.wav,media content,media content,media content',
  ])
})

it('shows inline media in the dialog and follows the selected input experiment', async () => {
  const table = await mountTable()
  await table.get('.id-cell').trigger('click')
  read.mockClear()
  const dialog = mount(TracesDialog, { props: { visible: true, modelsInfo }, global })
  await flushPromises()
  expect(dialog.text()).toContain('voice.wav')
  expect(dialog.findAll('audio')).toHaveLength(1)
  expect(dialog.findAll('img')).toHaveLength(2)
  expect(dialog.findAll('video')).toHaveLength(2)
  expect(dialog.findAll('[aria-label^="Download "]')).toHaveLength(5)
  await dialog.get('[aria-label="Download voice"]').trigger('click')
  expect(downloadFileFromBlob).toHaveBeenCalledWith(expect.any(Blob), 'eval-1_voice.wav')
  dialog.getComponent(LuiSelect).vm.$emit('update:modelValue', 'b')
  await flushPromises()
  expect(read).toHaveBeenLastCalledWith('b', { file_path: '_media/evals/voice.wav' })
})

it('ignores malformed markers and reports missing attachments without leaving a stale preview', async () => {
  const field = mount(EvalField, { props: { title: 'mel', value: image, modelId: 'a' }, global })
  await flushPromises()
  expect(field.find('img').exists()).toBe(true)
  read.mockRejectedValueOnce(new Error('missing'))
  await field.setProps({ modelId: 'b' })
  await flushPromises()
  expect(field.find('img').exists()).toBe(false)
  expect(field.get('[role="alert"]').text()).toBe('Could not load media')
  expect(URL.revokeObjectURL).toHaveBeenCalled()
  for (const value of [
    '_media/evals/mel.png',
    JSON.stringify(image),
    { _media: { ...image._media, file_path: '_media/evals/../x.png' } },
    { _media: null },
  ]) {
    await field.setProps({ value })
    expect(field.find('[aria-label^="Download "]').exists()).toBe(false)
  }
  expect(read).toHaveBeenCalledTimes(2)
})
