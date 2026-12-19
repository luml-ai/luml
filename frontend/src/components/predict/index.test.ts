import { flushPromises, mount } from '@vue/test-utils'
import { ref } from 'vue'
import { afterEach, beforeEach, describe, expect, it, vi } from 'vitest'
import Predict from './index.vue'

const { startPredict, addToast, downloadFileFromBlob } = vi.hoisted(() => ({
  startPredict: vi.fn(),
  addToast: vi.fn(),
  downloadFileFromBlob: vi.fn(),
}))
const fileData = ref({ name: 'inputs.csv' })

vi.mock('@/lib/data-processing/DataProcessingWorker', () => ({
  DataProcessingWorker: { startPredict, deallocateModels: vi.fn().mockResolvedValue(undefined) },
}))
vi.mock('@luml/lui', async (original) => ({
  ...(await original<typeof import('@luml/lui')>()),
  useToast: () => ({ add: addToast }),
}))
vi.mock('@/lib/analytics/AnalyticsService', () => ({
  AnalyticsService: { track: vi.fn() },
  AnalyticsTrackKeysEnum: { predict: 'predict' },
}))
vi.mock('@/hooks/useDataTable', () => ({
  useDataTable: () => ({
    fileData,
    isUploadWithErrors: ref(false),
    getDataForTraining: () => ({ text: ['first', 'bad', 'last'] }),
    onSelectFile: vi.fn(),
    onRemoveFile: vi.fn(),
  }),
}))
vi.mock('@/helpers/helpers', async (importOriginal) => ({
  ...(await importOriginal<typeof import('@/helpers/helpers')>()),
  downloadFileFromBlob,
}))

function mountPredict(manualFields = ['text']) {
  return mount(Predict, {
    props: { task: 'prompt_optimization', modelId: 'model', manualFields },
    global: {
      stubs: {
        FileInput: {
          props: ['successMessageOnly', 'error'],
          template:
            '<div>{{ successMessageOnly }}<span v-if="error">Prediction failed</span></div>',
        },
      },
    },
  })
}

async function readBlob(blob: Blob): Promise<string> {
  return new Promise((resolve) => {
    const reader = new FileReader()
    reader.onload = () => resolve(reader.result as string)
    reader.readAsText(blob)
  })
}

describe('Predict', () => {
  let wrapper: ReturnType<typeof mountPredict>

  beforeEach(() => {
    startPredict.mockReset()
    fileData.value = { name: 'inputs.csv' }
    wrapper = mountPredict()
  })

  afterEach(() => wrapper.unmount())

  async function selectMode(mode: 'Manual' | 'Upload file'): Promise<void> {
    const option = wrapper.findAll('button').find((button) => button.text() === mode)
    if (!option) throw new Error('Missing prediction mode ' + mode)
    await option.trigger('click')
  }

  async function predictFile() {
    await selectMode('Upload file')
    await wrapper.get('button[type="submit"]').trigger('click')
    await flushPromises()
  }

  it('downloads aligned partial results with row errors and shows the failed count', async () => {
    startPredict.mockResolvedValue({
      predictions: [{ result: 'first' }, null, { result: 'last' }],
      prediction_errors: [null, 'Invalid structured response', null],
    })

    await predictFile()

    expect(wrapper.text()).toContain('1 of 3 rows failed')
    expect(addToast).not.toHaveBeenCalled()
    await wrapper.get('button[type="submit"]').trigger('click')
    const csv = await readBlob(downloadFileFromBlob.mock.calls[0][0])
    expect(csv).toBe(
      'text,prediction,prediction_error\n' +
        'first,"{""result"":""first""}",\n' +
        'bad,,Invalid structured response\n' +
        'last,"{""result"":""last""}",',
    )

    fileData.value = { name: 'replacement.csv' }
    await flushPromises()
    expect(wrapper.text()).not.toContain('rows failed')
    expect(wrapper.text()).not.toContain('Download')
  })

  it('keeps successful CSV downloads without an error column', async () => {
    startPredict.mockResolvedValue({ predictions: ['first', 'second', 'last'] })

    await predictFile()

    expect(wrapper.text()).not.toContain('rows failed')
    await wrapper.get('button[type="submit"]').trigger('click')
    expect(await readBlob(downloadFileFromBlob.mock.calls[0][0])).toBe(
      'text,prediction\nfirst,first\nbad,second\nlast,last',
    )
  })

  it.each(['Invalid structured response', 'Unauthorized', 'Timed out'])(
    'shows a batch error without a download for %s',
    async (message) => {
      startPredict.mockRejectedValue(new Error(message))

      await predictFile()

      expect(addToast).toHaveBeenCalledWith(expect.objectContaining({ detail: message }))
      expect(wrapper.text()).toContain('Prediction failed')
      expect(wrapper.text()).not.toContain('Download')
    },
  )

  it('retains literal feature names and values across prediction modes', async () => {
    wrapper.unmount()
    wrapper = mountPredict(['a.b', 'tags[0]'])
    const [first, second] = wrapper.findAll('input')
    expect(wrapper.get('button[type="submit"]').attributes('disabled')).toBeDefined()
    await first.setValue('hello')
    await second.setValue('42')
    await selectMode('Upload file')
    expect(wrapper.find('.manual').exists()).toBe(false)
    await selectMode('Manual')
    startPredict.mockResolvedValue({ predictions: ['ok'] })
    await wrapper.get('button[type="submit"]').trigger('click')
    await flushPromises()
    expect(startPredict).toHaveBeenCalledWith(
      { data: { 'a.b': ['hello'], 'tags[0]': [42] }, model_id: 'model' },
      expect.anything(),
    )
    expect(wrapper.get('textarea').element.value).toBe('ok')
  })

  it('keeps displaying an error for a failed manual prediction', async () => {
    startPredict.mockRejectedValue(new Error('Invalid structured response'))

    await wrapper.get('input').setValue('bad')
    await wrapper.get('button[type="submit"]').trigger('click')
    await flushPromises()

    expect(addToast).toHaveBeenCalledWith(
      expect.objectContaining({ detail: 'Invalid structured response' }),
    )
    expect(wrapper.get('textarea').element.value).toBe('')
  })
})
