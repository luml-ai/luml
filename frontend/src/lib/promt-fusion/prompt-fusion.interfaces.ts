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
  gpt4o = 'gpt-4o',
  gpt4o_mini = 'gpt-4o-mini',
  gpt4_1 = 'gpt-4.1',
  gpt4_1_mini = 'gpt-4.1-mini',
  gpt4_1_nano = 'gpt-4.1-nano',
  haiku = 'claude-haiku-4-5-20251001',
  sonnet = 'claude-sonnet-4-6',
  opus = 'claude-opus-4-6',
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
