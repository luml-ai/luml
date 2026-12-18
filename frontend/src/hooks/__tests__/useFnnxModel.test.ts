import { afterEach, beforeEach, describe, expect, it, vi } from 'vitest'
import { FNNX_PRODUCER_TAGS_MANIFEST_ENUM as Tags } from '@/lib/fnnx/FnnxService'
import { useFnnxModel } from '../useFnnxModel'

const { fromBuffer, getManifest, warmup } = vi.hoisted(() => ({
  fromBuffer: vi.fn(),
  getManifest: vi.fn(),
  warmup: vi.fn(),
}))

vi.mock('@fnnx-ai/web', () => ({ Model: { fromBuffer } }))

const buffer = new ArrayBuffer(1)
const file = Object.assign(new File(['model'], 'model.luml'), { arrayBuffer: async () => buffer })
const model = { getManifest, warmup }

beforeEach(() => {
  vi.stubGlobal('Worker', vi.fn())
  fromBuffer.mockResolvedValue(model)
  getManifest.mockReturnValue({ variant: 'pipeline', producer_tags: [Tags.tabular_regression_v1] })
})

afterEach(() => {
  vi.unstubAllGlobals()
})

describe('browser model loading', () => {
  it.each([Tags.tabular_classification_v1, Tags.tabular_regression_v1])(
    'warms up and releases a %s pipeline locally',
    async (tag) => {
      getManifest.mockReturnValue({ variant: 'pipeline', producer_tags: ['other', tag] })
      const hook = useFnnxModel()
      await expect(hook.createModelFromFile(file)).resolves.toBe(true)
      expect(fromBuffer).toHaveBeenCalledWith(buffer)
      expect(warmup).toHaveBeenCalledOnce()
      expect(hook.currentTag.value).toBe(tag)
      expect(hook.model.value).toEqual(model)
      hook.removeModel()
      expect(hook.model.value).toBeNull()
      expect(hook.currentTag.value).toBeNull()
      expect(Worker).not.toHaveBeenCalled()
    },
  )

  it.each([
    { variant: 'pyfunc', producer_tags: [Tags.prompt_optimization_v1] },
    { variant: 'pyfunc', producer_tags: [Tags.forecasting_v1] },
    { variant: 'pyfunc', producer_tags: [Tags.tabular_classification_v1] },
    { variant: 'pipeline', producer_tags: [Tags.prompt_optimization_v1] },
    { variant: 'pipeline', producer_tags: ['unknown'] },
    { variant: 'pipeline', producer_tags: [] },
    { variant: 'pipeline' },
  ])('skips execution of unsupported manifest %o', async (manifest) => {
    const hook = useFnnxModel()
    await hook.createModelFromFile(file)
    warmup.mockClear()
    getManifest.mockReturnValue(manifest)
    await expect(hook.createModelFromFile(file)).resolves.toBe(false)
    expect(Worker).not.toHaveBeenCalled()
    expect(warmup).not.toHaveBeenCalled()
    expect(hook.model.value).toBeNull()
    expect(hook.currentTag.value).toBeNull()
  })

  it('propagates errors without exposing an uninitialized model', async () => {
    const hook = useFnnxModel()
    warmup.mockRejectedValueOnce(new Error('Invalid pipeline'))
    await expect(hook.createModelFromFile(file)).rejects.toThrow('Invalid pipeline')
    expect(hook.model.value).toBeNull()
    expect(hook.currentTag.value).toBeNull()
  })

  it('rejects invalid extensions before replacing a loaded model', async () => {
    const hook = useFnnxModel()
    await hook.createModelFromFile(file)
    await expect(hook.createModelFromFile(new File([], 'invalid.zip'))).rejects.toThrow(
      'Incorrect file format',
    )
    expect(fromBuffer).toHaveBeenCalledOnce()
    expect(hook.model.value).toEqual(model)
  })
})
