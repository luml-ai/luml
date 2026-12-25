import type {
  FieldVariant,
  NodeTypeEnum,
  PromptFieldTypeEnum,
} from '@/components/express-tasks/prompt-fusion/interfaces'
import type { Node } from '@vue-flow/core'

export interface BaseProviderInfo {
  id: ProvidersEnum
  image: string
  name: string
  status: ProviderStatus
  settings: ProviderSetting[]
  disabled?: boolean
}

export enum ProvidersEnum {
  openAi = 'openAi',
  anthropic = 'anthropic',
  custom = 'custom',
}

export enum ProviderModelsEnum {
  astra = 'gpt-6.3-astra',
  sol = 'gpt-6.2-sol',
  terra = 'gpt-6.1-terra',
  luna = 'gpt-6-luna',
  gpt5_5 = 'gpt-5.5',
  gpt5_4_mini = 'gpt-5.4-mini',
  gpt5_4_nano = 'gpt-5.4-nano',
  opus = 'claude-opus-5-5',
  sonnet = 'claude-sonnet-5-5',
  haiku = 'claude-haiku-5-5',
  sonnet4_6 = 'claude-sonnet-4-6',
  haiku4_5 = 'claude-haiku-4-5',
  custom = 'custom',
}

export enum ModelTypeEnum {
  teacher = 'teacher',
  student = 'student',
}

export enum ProviderStatus {
  connected = 'connected',
  disconnected = 'disconnected',
}

export enum EvaluationModesEnum {
  exactMatch = 'Exact match',
  llmBased = 'LLM-as-a-judge',
  none = 'None',
}

export interface ProviderSetting {
  id: 'apiKey' | 'apiBase' | 'apiFormat' | 'model'
  label: string
  required: boolean
  placeholder: string
  value: string
}

export interface ProviderModel {
  id: ProviderModelsEnum
  label: string
  icon: string
}

export interface ProviderWithModels {
  label: string
  providerId: ProvidersEnum
  items: ProviderModel[]
}

export interface PromptFusionPayload {
  data: PayloadData
  settings: PayloadSettings
  trainingData: Record<string, []>
}

export interface PayloadData {
  edges: PayloadEdge[]
  nodes: PayloadNode[]
}

export interface PayloadEdge {
  id: string
  sourceNode: string
  sourceField: string
  targetNode: string
  targetField: string
}

export interface PayloadNode extends Node {
  id: string
  data: PayloadNodeData
}

export interface PayloadNodeData {
  fields: PayloadNodeField[]
  type: NodeTypeEnum
  label: string
  hint?: string
}

export interface PayloadNodeField {
  id: string
  value: string
  variant: FieldVariant
  type: PromptFieldTypeEnum
  variadic: boolean
}

export interface PayloadSettings {
  taskDescription: string
  teacher: PayloadProviderData
  student: PayloadProviderData
  evaluationMode: EvaluationModesEnum
  criteriaList: string[]
}

export interface PayloadProviderData {
  providerId: ProvidersEnum
  modelId: string
  providerSettings: Record<string, string>
}
