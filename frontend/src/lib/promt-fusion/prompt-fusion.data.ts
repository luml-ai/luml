import {
  ProviderModelsEnum,
  ProvidersEnum,
  ProviderStatus,
  type BaseProviderInfo,
  type ProviderSetting,
  type ProviderWithModels,
} from './prompt-fusion.interfaces'
import OpenAi from '@/assets/img/providers/open-ai.svg'
import Anthropic from '@/assets/img/providers/anthropic.svg'
import Custom from '@/assets/img/providers/custom.svg'
import GptModel from '@/assets/img/providers/gpt-model.svg'
import { loadSavedProviderSettings, type SavedProviderSettings } from './provider-settings.storage'

export const apiFormats = [
  { label: 'OpenAI', value: 'openai' },
  { label: 'Anthropic', value: 'anthropic' },
]

export function isValidBaseUrl(value: string): boolean {
  if (!/^https?:\/\//i.test(value) || /[\s?#\\]/.test(value)) return false
  try {
    const url = new URL(value)
    return !url.username && !url.password
  } catch {
    return false
  }
}

export function getProviderStatus(settings: ProviderSetting[]): ProviderStatus {
  const valid = settings.every(({ id, value, required }) => {
    if (required && !value.trim()) return false
    if (id === 'apiBase') return isValidBaseUrl(value)
    if (id === 'apiFormat') return apiFormats.some((format) => format.value === value)
    return true
  })
  return valid ? ProviderStatus.connected : ProviderStatus.disconnected
}

export const getProviders = (saved: SavedProviderSettings = {}): BaseProviderInfo[] => {
  const apiKey = (provider: ProvidersEnum): ProviderSetting => ({
    id: 'apiKey',
    label: 'API Key',
    required: provider !== ProvidersEnum.custom,
    placeholder: provider === ProvidersEnum.custom ? 'Optional' : 'Enter your API Key',
    value: saved[provider]?.apiKey || '',
  })
  const providers: Omit<BaseProviderInfo, 'status'>[] = [
    {
      id: ProvidersEnum.openAi,
      image: OpenAi,
      name: 'OpenAI',
      settings: [apiKey(ProvidersEnum.openAi)],
    },
    {
      id: ProvidersEnum.anthropic,
      image: Anthropic,
      name: 'Anthropic',
      settings: [apiKey(ProvidersEnum.anthropic)],
    },
    {
      id: ProvidersEnum.custom,
      image: Custom,
      name: 'Custom',
      settings: [
        {
          id: 'apiFormat',
          label: 'API format',
          required: true,
          placeholder: 'Select an API format',
          value: saved.custom?.apiFormat ?? 'openai',
        },
        {
          id: 'apiBase',
          label: 'Base URL',
          required: true,
          placeholder: 'https://example.com/v1',
          value: saved.custom?.apiBase || '',
        },
        {
          id: 'model',
          label: 'Model',
          required: true,
          placeholder: 'Enter the model ID',
          value: saved.custom?.model || '',
        },
        apiKey(ProvidersEnum.custom),
      ],
    },
  ]
  return providers.map((provider) => ({
    ...provider,
    status: getProviderStatus(provider.settings),
  }))
}

export const loadProviders = async (): Promise<BaseProviderInfo[]> =>
  getProviders(await loadSavedProviderSettings())

export const applySavedProviders = (
  providers: BaseProviderInfo[],
  savedProviders: BaseProviderInfo[],
) => {
  for (const saved of savedProviders) {
    if (saved.status !== ProviderStatus.connected) continue
    const current = providers.find((provider) => provider.id === saved.id)
    if (!current || current.status === ProviderStatus.connected) continue
    current.settings = saved.settings
    current.status = saved.status
  }
}

const openAiModels = [
  ProviderModelsEnum.gpt4o,
  ProviderModelsEnum.gpt4o_mini,
  ProviderModelsEnum.gpt4_1,
  ProviderModelsEnum.gpt4_1_mini,
  ProviderModelsEnum.gpt4_1_nano,
].map((id) => ({ id, label: id, icon: GptModel }))

const anthropicModels = [
  ProviderModelsEnum.haiku,
  ProviderModelsEnum.sonnet,
  ProviderModelsEnum.opus,
].map((id) => ({ id, label: id, icon: Anthropic }))

export function getProviderModels(provider: BaseProviderInfo): ProviderWithModels {
  const group = { label: provider.name, providerId: provider.id }
  switch (provider.id) {
    case ProvidersEnum.openAi:
      return { ...group, items: openAiModels }
    case ProvidersEnum.anthropic:
      return { ...group, items: anthropicModels }
    case ProvidersEnum.custom: {
      const model = provider.settings.find((setting) => setting.id === 'model')?.value
      return {
        ...group,
        items: [{ id: ProviderModelsEnum.custom, label: `Custom · ${model}`, icon: Custom }],
      }
    }
  }
}
