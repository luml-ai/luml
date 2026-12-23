import { flushPromises, mount } from '@vue/test-utils'
import { defineComponent } from 'vue'
import { beforeEach, describe, expect, it, vi } from 'vitest'
import PrimeVue from 'primevue/config'
import Button from 'primevue/button'

const { addToast, training, prediction, deallocate } = vi.hoisted(() => ({
  addToast: vi.fn(),
  training: vi.fn(),
  prediction: vi.fn(),
  deallocate: vi.fn(),
}))

vi.mock('primevue', async (importOriginal) => ({
  ...(await importOriginal<typeof import('primevue')>()),
  useToast: () => ({ add: addToast }),
}))
vi.mock('primevue/usetoast', () => ({ useToast: () => ({ add: addToast }) }))
vi.mock('@/lib/data-processing/DataProcessingWorker', () => ({
  DataProcessingWorker: {
    startTraining: training,
    startPredict: prediction,
    deallocateModels: deallocate,
  },
}))

import UploadData from '../UploadData.vue'
import FileInput from '@/components/ui/FileInput.vue'
import { useModelTraining } from '@/hooks/useModelTraining'
import { Tasks } from '@/lib/data-processing/interfaces'

beforeEach(() => vi.clearAllMocks())

const global = {
  plugins: [PrimeVue],
  components: { DButton: Button },
  stubs: { FileInput: true },
}

describe('first-use loading feedback', () => {
  it('keeps FNNX upload loading until model initialization completes', async () => {
    let resolve!: (supported: boolean) => void
    const uploadCallback = vi.fn(
      () =>
        new Promise<boolean>((done) => {
          resolve = done
        }),
    )
    const wrapper = mount(UploadData, {
      props: { uploadCallback, removeCallback: vi.fn() },
      global,
    })
    wrapper.getComponent(FileInput).vm.$emit('select-file', new File(['model'], 'model.luml'))
    await flushPromises()
    expect(wrapper.getComponent(FileInput).props('loading')).toBe(true)
    expect(wrapper.findAll('button').at(-1)!.attributes('disabled')).toBeDefined()
    resolve(true)
    await flushPromises()
    expect(wrapper.getComponent(FileInput).props('loading')).toBe(false)
    expect(wrapper.findAll('button').at(-1)!.attributes('disabled')).toBeUndefined()
    wrapper.unmount()
  })

  it('keeps express training loading until the worker finishes initialization and training', async () => {
    let reject!: (reason: Error) => void
    training.mockReturnValue(
      new Promise((_resolve, fail) => {
        reject = fail
      }),
    )
    let hook!: ReturnType<typeof useModelTraining>
    const wrapper = mount(
      defineComponent({
        setup() {
          hook = useModelTraining('tabular')
          return () => null
        },
      }),
    )
    const pending = hook.startTraining({ data: {}, target: 'y', task: Tasks.TABULAR_REGRESSION })
    expect(hook.isLoading.value).toBe(true)
    reject(new Error('Download failed'))
    await pending
    expect(hook.isLoading.value).toBe(false)
    expect(addToast).toHaveBeenCalledWith(expect.objectContaining({ detail: 'Download failed' }))
    wrapper.unmount()
  })

  it('clears express prediction loading and shows a toast when the worker rejects', async () => {
    prediction.mockRejectedValue(new Error('Python failed'))
    let hook!: ReturnType<typeof useModelTraining>
    const wrapper = mount(
      defineComponent({
        setup() {
          hook = useModelTraining('tabular')
          return () => null
        },
      }),
    )
    const pending = hook.startPredict({ model_id: 'model', data: {} })
    expect(hook.isLoading.value).toBe(true)
    await expect(pending).resolves.toBeUndefined()
    expect(hook.isLoading.value).toBe(false)
    expect(addToast).toHaveBeenCalledWith(
      expect.objectContaining({ severity: 'error', detail: 'Python failed' }),
    )
    wrapper.unmount()
  })
})

it('clears the uploaded model on removal', async () => {
  const removeCallback = vi.fn()
  const wrapper = mount(UploadData, {
    props: { uploadCallback: vi.fn().mockResolvedValue(true), removeCallback },
    global,
  })
  const input = wrapper.getComponent(FileInput)
  input.vm.$emit('select-file', new File(['model'], 'model.luml'))
  await flushPromises()
  expect(input.props('file')).toEqual({ name: 'model.luml', size: 5 })
  input.vm.$emit('remove-file')
  await flushPromises()
  expect(removeCallback).toHaveBeenCalledOnce()
  expect(input.props('file')).toEqual({})
  expect(wrapper.findAll('button').at(-1)!.attributes('disabled')).toBeDefined()
  wrapper.unmount()
})

it('ignores another upload while model creation is pending', async () => {
  let resolve!: (supported: boolean) => void
  const uploadCallback = vi.fn(
    () =>
      new Promise<boolean>((done) => {
        resolve = done
      }),
  )
  const wrapper = mount(UploadData, { props: { uploadCallback, removeCallback: vi.fn() }, global })
  wrapper.getComponent(FileInput).vm.$emit('select-file', new File(['first'], 'first.luml'))
  await flushPromises()
  wrapper.getComponent(FileInput).vm.$emit('select-file', new File(['second'], 'second.luml'))
  await flushPromises()
  expect(uploadCallback).toHaveBeenCalledTimes(1)
  resolve(true)
  await flushPromises()
  wrapper.unmount()
})

it('disables continue after a replacement upload fails', async () => {
  const uploadCallback = vi
    .fn()
    .mockResolvedValueOnce(true)
    .mockRejectedValueOnce(new Error('Invalid model'))
  const wrapper = mount(UploadData, { props: { uploadCallback, removeCallback: vi.fn() }, global })
  wrapper.getComponent(FileInput).vm.$emit('select-file', new File(['first'], 'first.luml'))
  await flushPromises()
  wrapper.getComponent(FileInput).vm.$emit('select-file', new File(['invalid'], 'invalid.luml'))
  await flushPromises()
  expect(wrapper.findAll('button').at(-1)!.attributes('disabled')).toBeDefined()
  wrapper.unmount()
})
