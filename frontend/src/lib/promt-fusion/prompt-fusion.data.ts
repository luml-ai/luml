import {
  ProviderModelsEnum,
  ProvidersEnum,
  ProviderStatus,
  type BaseProviderInfo,
  type ProviderSetting,
  type ProviderWithModels,
} from './prompt-fusion.interfaces'
import OpenAi from '@/assets/img/providers/gpt-model.svg'
import Anthropic from '@/assets/img/providers/anthropic.svg'
import Custom from '@/assets/img/providers/custom.svg'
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

const modelLabels: Record<Exclude<ProviderModelsEnum, ProviderModelsEnum.custom>, string> = {
  [ProviderModelsEnum.astra]: 'GPT-6.3 Astra',
  [ProviderModelsEnum.sol]: 'GPT-6.2 Sol',
  [ProviderModelsEnum.terra]: 'GPT-6.1 Terra',
  [ProviderModelsEnum.luna]: 'GPT-6 Luna',
  [ProviderModelsEnum.gpt5_5]: 'GPT-5.5',
  [ProviderModelsEnum.gpt5_4_mini]: 'GPT-5.4 mini',
  [ProviderModelsEnum.gpt5_4_nano]: 'GPT-5.4 nano',
  [ProviderModelsEnum.opus]: 'Claude Opus 5.5',
  [ProviderModelsEnum.sonnet]: 'Claude Sonnet 5.5',
  [ProviderModelsEnum.haiku]: 'Claude Haiku 5.5',
  [ProviderModelsEnum.sonnet4_6]: 'Claude Sonnet 4.6',
  [ProviderModelsEnum.haiku4_5]: 'Claude Haiku 4.5',
}

export function getProviderModels(provider: BaseProviderInfo): ProviderWithModels {
  const group = { label: provider.name, providerId: provider.id }
  const icon = provider.image
  if (provider.id === ProvidersEnum.custom) {
    const model = provider.settings.find((setting) => setting.id === 'model')?.value
    return {
      ...group,
      items: [{ id: ProviderModelsEnum.custom, label: `Custom · ${model}`, icon }],
    }
  }
  const prefix = provider.id === ProvidersEnum.openAi ? 'gpt-' : 'claude-'
  const items = Object.values(ProviderModelsEnum)
    .filter((id) => id !== ProviderModelsEnum.custom)
    .filter((id) => id.startsWith(prefix))
    .map((id) => ({ id, label: modelLabels[id], icon }))
  return { ...group, items }
}
