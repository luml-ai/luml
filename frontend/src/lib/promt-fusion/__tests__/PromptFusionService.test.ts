import { afterEach, describe, expect, it, vi } from 'vitest'

vi.mock('@/utils/services/SecretCipherService')
vi.mock('@/lib/data-processing/DataProcessingWorker', () => ({
  DataProcessingWorker: {
    startTraining: vi.fn(),
    deallocateModels: vi.fn().mockResolvedValue([null]),
  },
}))

import { DataProcessingWorker } from '@/lib/data-processing/DataProcessingWorker'
import { promptFusionService } from '../PromptFusionService'
import { getProviders, loadProviders } from '../prompt-fusion.data'
import { ProviderModelsEnum, ProvidersEnum } from '../prompt-fusion.interfaces'
import { LocalStorageService } from '@/utils/services/LocalStorageService'
import { WEBWORKER_ROUTES_ENUM } from '@/lib/data-processing/interfaces'

afterEach(() => vi.useRealTimers())

describe('prompt optimization providers', () => {
  const custom = { apiBase: 'https://gateway.test/v1', apiFormat: 'openai', model: 'gpt-6-luna' }
  const flow = {
    nodes: [],
    edges: [],
    position: [0, 0] as [number, number],
    zoom: 1,
    viewport: { x: 0, y: 0, zoom: 1 },
  }

  afterEach(async () => {
    localStorage.clear()
    await promptFusionService.resetState()
    vi.clearAllMocks()
  })

  it('uses the same icons in settings and model choices', () => {
    const providers = getProviders({
      openAi: { apiKey: 'key' },
      anthropic: { apiKey: 'key' },
      custom,
    })
    promptFusionService.restoreSavedProviders(providers)
    for (const provider of providers) {
      const group = promptFusionService.availableModels.find((p) => p.providerId === provider.id)
      expect(group?.items.length).toBeGreaterThan(0)
      for (const item of group!.items) expect(item.icon).toBe(provider.image)
    }
  })

  it('clears only disconnected models and discards the old optimization payload', () => {
    promptFusionService.restoreSavedProviders(
      getProviders({ openAi: { apiKey: 'key' }, anthropic: { apiKey: 'key' } }),
    )
    promptFusionService.updateTeacherModel(ProviderModelsEnum.sonnet)
    promptFusionService.updateStudentModel(ProviderModelsEnum.luna)
    promptFusionService.prepareData(flow)
    const openAi = getProviders().find((provider) => provider.id === ProvidersEnum.openAi)!
    promptFusionService.updateProviderSettings(openAi.id, openAi.settings)

    expect(promptFusionService.studentModel).toBeNull()
    expect(promptFusionService.teacherModel).toBe(ProviderModelsEnum.sonnet)
    expect(promptFusionService.payload).toBeNull()
    expect(() => promptFusionService.prepareData(flow)).toThrow('Select a student model')
  })

  it('keeps a Custom model distinct from a built-in model with the same name', () => {
    const providers = getProviders({
      openAi: { apiKey: 'fixed-key', apiBase: 'https://ignored.test' },
      custom,
    })
    expect(providers.map((p) => p.name)).toEqual(['OpenAI', 'Anthropic', 'Custom'])
    promptFusionService.restoreSavedProviders(providers)
    promptFusionService.updateTeacherModel(ProviderModelsEnum.luna)
    promptFusionService.updateStudentModel(ProviderModelsEnum.custom)
    promptFusionService.prepareData(flow)
    expect(promptFusionService.payload?.settings.teacher).toEqual({
      providerId: 'openAi',
      modelId: 'gpt-6-luna',
      providerSettings: { apiKey: 'fixed-key' },
    })
    expect(promptFusionService.payload?.settings.student).toEqual({
      providerId: 'custom',
      modelId: 'gpt-6-luna',
      providerSettings: { apiFormat: 'openai', apiBase: custom.apiBase, apiKey: '' },
    })
  })

  it('restores a saved optional key with the endpoint and applies model changes', async () => {
    LocalStorageService.set('providersSettings', {
      saveApiKeys: true,
      custom: { ...custom, apiFormat: 'anthropic', apiKey: 'custom-key' },
      anthropic: { apiKey: 'fixed-key' },
    })
    await promptFusionService.resetState()
    promptFusionService.restoreSavedProviders(await loadProviders())
    promptFusionService.updateTeacherModel(ProviderModelsEnum.custom)
    promptFusionService.updateStudentModel(ProviderModelsEnum.sonnet)
    promptFusionService.prepareData(flow)
    expect(promptFusionService.payload?.settings.teacher.providerSettings).toEqual({
      apiBase: custom.apiBase,
      apiFormat: 'anthropic',
      apiKey: 'custom-key',
    })
    expect(promptFusionService.payload?.settings.student).toEqual({
      providerId: 'anthropic',
      modelId: 'claude-sonnet-5-5',
      providerSettings: { apiKey: 'fixed-key' },
    })
    const edited = getProviders({ custom: { ...custom, model: 'new-model' } })
    const settings = edited.find((provider) => provider.id === ProvidersEnum.custom)!.settings
    promptFusionService.updateProviderSettings(ProvidersEnum.custom, settings)
    promptFusionService.prepareData(flow)
    expect(promptFusionService.payload?.settings.teacher.modelId).toBe('new-model')
    const group = promptFusionService.availableModels.find((p) => p.providerId === 'custom')
    expect(group?.items[0].label).toContain('new-model')
  })

  it.each([
    { model: '  ' },
    { apiFormat: 'other' },
    { apiBase: '' },
    { apiBase: 'file:///path' },
    { apiBase: 'https://user:pass@gateway.test' },
    { apiBase: 'https://gateway.test?key=secret' },
    { apiBase: 'https://gateway.test#fragment' },
  ])('does not connect providers with invalid settings %o', (overrides) => {
    promptFusionService.restoreSavedProviders(
      getProviders({ anthropic: { apiKey: ' ' }, custom: { ...custom, ...overrides } }),
    )
    expect(promptFusionService.availableModels).toEqual([])
  })
})

describe('prompt fusion first-use loading', () => {
  it('keeps training active during initialization and clears it after initialization fails', async () => {
    vi.useFakeTimers()
    let reject!: (reason: Error) => void
    vi.mocked(DataProcessingWorker.startTraining).mockReturnValue(
      new Promise((_resolve, fail) => {
        reject = fail
      }),
    )
    const states = vi.fn()
    promptFusionService.on('CHANGE_TRAINING_STATE', states)
    const pending = promptFusionService.runOptimization()
    expect(promptFusionService.isTrainingActive).toBe(true)
    await vi.runAllTimersAsync()
    expect(states).toHaveBeenLastCalledWith(true)
    reject(new Error('Download failed'))
    await expect(pending).rejects.toThrow('Download failed')
    expect(promptFusionService.isTrainingActive).toBe(false)
    await vi.runAllTimersAsync()
    expect(states).toHaveBeenLastCalledWith(false)
    promptFusionService.off('CHANGE_TRAINING_STATE', states)
  })
})

describe('prompt fusion cleanup', () => {
  it('deallocates the stored prompt model while resetting its ID', async () => {
    promptFusionService.modelId = 'prompt'
    await promptFusionService.resetState()
    expect(DataProcessingWorker.deallocateModels).toHaveBeenCalledExactlyOnceWith(
      ['prompt'],
      WEBWORKER_ROUTES_ENUM.STORE_DEALLOCATE,
    )
    expect(promptFusionService.modelId).toBeNull()
    vi.mocked(DataProcessingWorker.deallocateModels).mockClear()
    await promptFusionService.resetState()
    expect(DataProcessingWorker.deallocateModels).toHaveBeenCalledWith(
      [],
      WEBWORKER_ROUTES_ENUM.STORE_DEALLOCATE,
    )
  })

  it('propagates cleanup failures', async () => {
    promptFusionService.modelId = 'prompt'
    vi.mocked(DataProcessingWorker.deallocateModels).mockRejectedValueOnce(
      new Error('Cleanup failed'),
    )
    await expect(promptFusionService.resetState()).rejects.toThrow('Cleanup failed')
    expect(promptFusionService.modelId).toBeNull()
    await promptFusionService.resetState()
  })
})

it('resets state immediately and preserves new state while cleanup is pending', async () => {
  let resolve!: (value: []) => void
  vi.mocked(DataProcessingWorker.deallocateModels).mockReturnValueOnce(
    new Promise((done) => {
      resolve = done
    }),
  )
  promptFusionService.modelId = 'old'
  promptFusionService.taskDescription = 'old task'
  const pending = promptFusionService.resetState()
  expect(promptFusionService.modelId).toBeNull()
  expect(promptFusionService.taskDescription).toBe('')
  promptFusionService.modelId = 'new'
  promptFusionService.taskDescription = 'new task'
  resolve([])
  await pending
  expect(promptFusionService.modelId).toBe('new')
  expect(promptFusionService.taskDescription).toBe('new task')
  await promptFusionService.resetState()
})
