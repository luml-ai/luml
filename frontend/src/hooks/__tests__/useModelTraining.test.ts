import { flushPromises, mount } from '@vue/test-utils'
import { defineComponent } from 'vue'
import { beforeEach, describe, expect, it, vi } from 'vitest'

const { train, predict, deallocate, addToast } = vi.hoisted(() => ({
  train: vi.fn(),
  predict: vi.fn(),
  deallocate: vi.fn(),
  addToast: vi.fn(),
}))

vi.mock('@luml/lui', async (original) => ({
  ...(await original<typeof import('@luml/lui')>()),
  useToast: () => ({ add: addToast }),
}))
vi.mock('@/lib/data-processing/DataProcessingWorker', () => ({
  DataProcessingWorker: {
    startTraining: train,
    startPredict: predict,
    deallocateModels: deallocate,
  },
}))

import { useModelTraining } from '../useModelTraining'
import { Tasks, WEBWORKER_ROUTES_ENUM } from '@/lib/data-processing/interfaces'
import { DataTableArquero } from '@/lib/data-table/DataTableArquero'

beforeEach(() => {
  train.mockResolvedValue({ status: 'success', model_id: 'trained', model: new Uint8Array([1]) })
  deallocate.mockResolvedValue([])
})

it('preserves CSV days, timestamp precision and offsets for training and prediction', async () => {
  const table = new DataTableArquero()
  const csv = [
    'day,time,y',
    '2020-01-01,2020-01-01T00:00:00.000Z,1',
    '2023-01-02,2023-01-02T03:04:00Z,2',
    '2023-01-02,2023-01-02T03:04:00+05:30,3',
  ].join('\n')
  await table.createFormCSV({ name: 'dates.csv', size: csv.length, text: async () => csv } as File)
  let hook!: ReturnType<typeof useModelTraining>
  const wrapper = mount(
    defineComponent({
      setup() {
        hook = useModelTraining('tabular')
        return () => null
      },
    }),
  )
  const data = table.getDataForTraining()
  await hook.startTraining({ data, target: 'y', task: Tasks.TABULAR_CLASSIFICATION })
  await hook.startPredict({ data, model_id: 'trained' })
  for (const call of [train, predict]) {
    expect(call.mock.lastCall?.[0].data).toEqual({
      day: ['2020-01-01', '2023-01-02', '2023-01-02'],
      time: ['2020-01-01T00:00:00.000Z', '2023-01-02T03:04:00Z', '2023-01-02T03:04:00+05:30'],
      y: [1, 2, 3],
    })
  }
  wrapper.unmount()
})

describe('training model cleanup', () => {
  it.each([
    ['tabular', WEBWORKER_ROUTES_ENUM.TABULAR_DEALLOCATE],
    ['prompt_optimization', WEBWORKER_ROUTES_ENUM.STORE_DEALLOCATE],
  ] as const)('uses the correct route when unmounting %s training', async (service, route) => {
    let hook!: ReturnType<typeof useModelTraining>
    const wrapper = mount(
      defineComponent({
        setup() {
          hook = useModelTraining(service)
          return () => null
        },
      }),
    )
    await hook.startTraining({ data: {}, target: 'y', task: Tasks.TABULAR_REGRESSION })
    wrapper.unmount()
    await flushPromises()
    expect(deallocate).toHaveBeenCalledWith(['trained'], route)
  })

  it('reports unmount cleanup failures', async () => {
    deallocate.mockRejectedValue(new Error('Cleanup failed'))
    const wrapper = mount(
      defineComponent({
        setup() {
          useModelTraining('tabular')
          return () => null
        },
      }),
    )
    wrapper.unmount()
    await flushPromises()
    expect(addToast).toHaveBeenCalledWith(expect.objectContaining({ detail: 'Cleanup failed' }))
  })
})
