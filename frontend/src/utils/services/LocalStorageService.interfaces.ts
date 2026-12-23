import type { ProvidersEnum } from '@/lib/promt-fusion/prompt-fusion.interfaces'

export interface LocalStorageProviderSettings {
  saveApiKeys?: boolean
  [ProvidersEnum.openAi]?: Record<string, string>
  [ProvidersEnum.anthropic]?: Record<string, string>
  [ProvidersEnum.custom]?: Record<string, string>
}

export interface LocalFlow {
  name: string
  address: string
  port: number
}
