import { Position, type Edge, type FlowExportObject } from '@vue-flow/core'
import {
  NodeTypeEnum,
  PROMPT_NODES_ICONS,
  type FieldVariant,
  type NodeData,
  type PromptNode,
} from '@/components/express-tasks/prompt-fusion/interfaces'
import type {
  BaseProviderInfo,
  PayloadData,
  PayloadNode,
  PayloadProviderData,
  PromptFusionPayload,
  ProviderModelsEnum,
  ProvidersEnum,
  ProviderSetting,
  ProviderWithModels,
} from './prompt-fusion.interfaces'
import { Observable } from '@/utils/observable/Observable'
import { EvaluationModesEnum, ProviderStatus } from './prompt-fusion.interfaces'
import {
  applySavedProviders,
  getProviderModels,
  getProviders,
  getProviderStatus,
} from './prompt-fusion.data'
import { parseProviderSettingsToObject } from '@/helpers/helpers'
import { DataProcessingWorker } from '../data-processing/DataProcessingWorker'
import {
  WEBWORKER_ROUTES_ENUM,
  type ClassificationMetrics,
  type TrainingData,
} from '../data-processing/interfaces'

type Events = {
  CHANGE_SETTINGS_STATUS: boolean
  CHANGE_OPTIMIZATION_STATE: boolean
  OPEN_PROVIDER_SETTINGS: ProvidersEnum
  CLOSE_PROVIDER_SETTINGS: undefined
  CHANGE_TEACHER_MODEL: ProviderModelsEnum | null
  CHANGE_STUDENT_MODEL: ProviderModelsEnum | null
  CHANGE_TRAINING_STATE: boolean
  CHANGE_PREDICT_VISIBLE: boolean
  CHANGE_MODEL_ID: string
  CHANGE_PREDICTION_FIELDS: string[] | null
  CHANGE_AVAILABLE_MODELS: ProviderWithModels[]
}

const initialState = {
  availableModels: [],
  isSettingsOpened: false,
  openedProviderSettings: null,
  isOptimizationOpened: false,
  teacherModel: null,
  studentModel: null,
  evaluationMode: EvaluationModesEnum.none,
  evaluationCriteriaList: [],
  nodesData: null,
  payload: null,
  isTrainingActive: false,
  isPredictVisible: false,
  modelId: null,
  taskDescription: '',
  trainingData: null,
  predictionFields: null,
  modelBlob: null,
}

class PromptFusionServiceClass extends Observable<Events> {
  providers = getProviders()
  availableModels: ProviderWithModels[] = initialState.availableModels
  isSettingsOpened = initialState.isSettingsOpened
  openedProviderSettings: ProvidersEnum | null = initialState.openedProviderSettings
  isOptimizationOpened = initialState.isOptimizationOpened
  teacherModel: ProviderModelsEnum | null = initialState.teacherModel
  studentModel: ProviderModelsEnum | null = initialState.studentModel
  evaluationMode: EvaluationModesEnum = initialState.evaluationMode
  evaluationCriteriaList: string[] = initialState.evaluationCriteriaList
  nodesData: PayloadData | null = initialState.nodesData
  payload: PromptFusionPayload | null = initialState.payload
  isTrainingActive = initialState.isTrainingActive
  isPredictVisible = initialState.isPredictVisible
  modelId: string | null = initialState.modelId
  taskDescription = initialState.taskDescription
  trainingData: Record<string, []> | null = initialState.trainingData
  predictionFields: string[] | null = initialState.predictionFields
  modelBlob: Blob | null = initialState.modelBlob
  inputs: string[] = []
  outputs: string[] = []

  openSettings() {
    this.isSettingsOpened = true
    this.emit('CHANGE_SETTINGS_STATUS', true)
  }

  closeSettings() {
    this.isSettingsOpened = false
    this.emit('CHANGE_SETTINGS_STATUS', false)
  }

  openProviderSettings(provider: ProvidersEnum) {
    this.openedProviderSettings = provider
    this.emit('OPEN_PROVIDER_SETTINGS', this.openedProviderSettings)
  }

  updateProviderSettings(provider: ProvidersEnum, settings: ProviderSetting[]) {
    const currentProvider = this.providers.find((prov) => prov.id === provider)
    if (!currentProvider) return
    this.payload = null
    currentProvider.settings = settings
    currentProvider.status = getProviderStatus(settings)
    this.changeAvailableModels()
  }

  restoreSavedProviders(savedProviders: BaseProviderInfo[]) {
    applySavedProviders(this.providers, savedProviders)
    this.changeAvailableModels()
  }

  closeProviderSettings() {
    this.openedProviderSettings = null
    this.emit('CLOSE_PROVIDER_SETTINGS')
  }

  changeOptimizationState(isOpen: boolean) {
    this.isOptimizationOpened = isOpen
    this.emit('CHANGE_OPTIMIZATION_STATE', isOpen)
  }

  changeAvailableModels() {
    this.availableModels = this.getConnectedProviders().map(getProviderModels)
    const available = new Set(
      this.availableModels.flatMap(({ items }) => items.map(({ id }) => id)),
    )
    if (this.teacherModel && !available.has(this.teacherModel)) this.updateTeacherModel(null)
    if (this.studentModel && !available.has(this.studentModel)) this.updateStudentModel(null)
    this.emit('CHANGE_AVAILABLE_MODELS', this.availableModels)
  }

  updateTeacherModel(model: ProviderModelsEnum | null) {
    this.teacherModel = model
    this.emit('CHANGE_TEACHER_MODEL', model)
  }

  updateStudentModel(model: ProviderModelsEnum | null) {
    this.studentModel = model
    this.emit('CHANGE_STUDENT_MODEL', model)
  }

  checkIsOptimizationAvailable() {
    if (!this.teacherModel) throw new Error('Teacher model is required!')
    if (!this.studentModel) throw new Error('Student model is required!')
    if (!this.taskDescription) throw new Error('Task description is required!')
    if (this.haveDuplicatedFields())
      throw new Error(
        'Optimization cannot proceed with identical field names in cards. Please review and rename duplicate fields.',
      )
    if (!this.nodesData?.nodes?.length) {
      throw new Error('Pipeline has no nodes. Please build your pipeline first.')
    }
    if (!this.nodesData?.edges?.length) {
      throw new Error('Pipeline nodes are not connected. Please connect your nodes.')
    }
  }

  getProviderSettings(providerId: ProvidersEnum) {
    return this.providers.find((provider) => provider.id === providerId)?.settings || []
  }

  async runOptimization() {
    this.isTrainingActive = true
    this.changeOptimizationState(false)
    this.emit('CHANGE_TRAINING_STATE', this.isTrainingActive)
    try {
      const result = await DataProcessingWorker.startTraining<TrainingData<ClassificationMetrics>>(
        { task_spec: this.payload as PromptFusionPayload },
        WEBWORKER_ROUTES_ENUM.PROMPT_OPTIMIZATION_TRAIN,
      )
      this.setModelId(result.model_id)
      this.savePredictionFields()
      this.saveModel(result.model)
    } finally {
      this.endTraining()
    }
  }

  prepareData(object: FlowExportObject) {
    this.prepareNodesData(object)
    if (!this.nodesData) throw new Error('Failed to retrieve data')
    const optimizationSettings = {
      taskDescription: this.taskDescription,
      teacher: this.getProviderData(this.teacherModel, 'teacher'),
      student: this.getProviderData(this.studentModel, 'student'),
      evaluationMode: this.evaluationMode,
      criteriaList: this.evaluationCriteriaList,
      inputs: this.inputs,
      outputs: this.outputs,
    }
    const payload = {
      data: this.nodesData,
      settings: optimizationSettings,
      trainingData: this.trainingData || {},
    }
    this.payload = payload
  }

  endTraining() {
    this.isTrainingActive = false
    this.emit('CHANGE_TRAINING_STATE', this.isTrainingActive)
  }

  togglePredict() {
    this.isPredictVisible = !this.isPredictVisible
    this.emit('CHANGE_PREDICT_VISIBLE', this.isPredictVisible)
  }

  saveTrainingData(data: Record<string, []>, inputFields: string[], outputFields: string[]) {
    this.trainingData = data
    this.inputs = inputFields
    this.outputs = outputFields
  }

  resetState() {
    const cleanup = DataProcessingWorker.deallocateModels(
      this.modelId ? [this.modelId] : [],
      WEBWORKER_ROUTES_ENUM.STORE_DEALLOCATE,
    )
    this.providers = getProviders()
    this.availableModels = initialState.availableModels
    this.isSettingsOpened = initialState.isSettingsOpened
    this.openedProviderSettings = initialState.openedProviderSettings
    this.isOptimizationOpened = initialState.isOptimizationOpened
    this.teacherModel = initialState.teacherModel
    this.studentModel = initialState.studentModel
    this.evaluationMode = initialState.evaluationMode
    this.evaluationCriteriaList = initialState.evaluationCriteriaList
    this.nodesData = initialState.nodesData
    this.payload = initialState.payload
    this.isTrainingActive = initialState.isTrainingActive
    this.isPredictVisible = initialState.isPredictVisible
    this.modelId = initialState.modelId
    this.taskDescription = initialState.taskDescription
    this.trainingData = initialState.trainingData
    this.predictionFields = initialState.predictionFields
    return cleanup
  }

  getConnectedProviders() {
    return this.providers.filter((provider) => {
      if (provider.disabled) return false
      return provider.status === ProviderStatus.connected
    })
  }

  downloadModel() {
    if (!this.modelBlob) throw new Error('Model not found')

    const timestamp = Date.now()
    const filename = `prompt-optimization_${timestamp}.luml`
    const url = URL.createObjectURL(this.modelBlob)
    const a = document.createElement('a')
    a.href = url
    a.download = filename
    document.body.appendChild(a)
    a.click()
    document.body.removeChild(a)
    URL.revokeObjectURL(url)
  }

  createFlowFromMetadata(metadata: PayloadData) {
    const nodes = metadata.nodes.map<PromptNode>((node) => ({
      ...node,
      type: 'custom',
      data: {
        ...node.data,
        icon: this.getNodeIconByNodeType(node.data.type),
        iconColor: this.getNodeIconColorByNodeType(node.data.type),
        showMenu: false,
        fields: node.data.fields.map((field) => ({
          ...field,
          handlePosition: this.getFieldHandlePosition(node.data.type, field.variant),
        })),
      },
      selected: false,
    }))
    const edges = metadata.edges.map<Edge>((edge) => ({
      id: edge.id,
      source: edge.sourceNode,
      target: edge.targetNode,
      sourceHandle: edge.sourceField,
      targetHandle: edge.targetField,
      type: 'custom',
    }))
    return { nodes, edges }
  }

  private haveDuplicatedFields() {
    return this.nodesData?.nodes.find((node) => {
      const values = node.data.fields.map((field) => field.value)
      return values.length !== new Set(values).size
    })
  }

  private prepareNodesData(object: FlowExportObject) {
    const edges = this.getEdgesFromObject(object)
    const nodes: PayloadNode[] = object.nodes.map<PayloadNode>((node) => {
      const nodeData = node.data as NodeData
      const data = {
        fields: this.getFieldsDataFromNodeData(nodeData),
        hint: nodeData.hint,
        type: nodeData.type,
        label: nodeData.label,
      }
      return { ...node, data } as PayloadNode
    })
    this.nodesData = { edges, nodes }
  }

  private getEdgesFromObject(object: FlowExportObject) {
    return object.edges.map((edge) => ({
      id: edge.id,
      sourceNode: edge.source,
      sourceField: edge.sourceHandle as string,
      targetNode: edge.target,
      targetField: edge.targetHandle as string,
    }))
  }

  private getFieldsDataFromNodeData(nodeData: NodeData) {
    return nodeData.fields.map((field) => ({
      id: field.id,
      value: field.value,
      variant: field.variant,
      type: field.type as string,
      variadic: !!field.variadic,
    }))
  }

  private getProviderData(
    selected: ProviderModelsEnum | null,
    role: 'teacher' | 'student',
  ): PayloadProviderData {
    if (!selected) throw new Error(`Select a ${role} model first.`)
    const group = this.availableModels.find(({ items }) =>
      items.some((item) => item.id === selected),
    )
    if (!group) throw new Error(`Check the provider settings for the ${role} model.`)
    const { providerId } = group
    const { model, ...providerSettings } = parseProviderSettingsToObject(
      this.getProviderSettings(providerId),
    )
    return { providerId, modelId: model ?? selected, providerSettings }
  }

  private setModelId(modelId: string) {
    this.modelId = modelId
    this.emit('CHANGE_MODEL_ID', this.modelId)
  }

  private savePredictionFields() {
    if (!this.nodesData) throw new Error('Create nodes data first')
    const fields = this.nodesData.nodes.reduce((acc: string[], node) => {
      node.data.fields.forEach((field) => {
        if (field.variant === 'input' && node.data.type === NodeTypeEnum.input)
          acc.push(field.value)
      })
      return acc
    }, [])
    if (fields.length) {
      this.predictionFields = fields
      this.emit('CHANGE_PREDICTION_FIELDS', this.predictionFields)
    }
  }

  private saveModel(model: Uint8Array<ArrayBuffer>) {
    if (!model) throw new Error('Model not found')
    this.modelBlob = new Blob([model])
  }

  private getNodeIconByNodeType(nodeType: NodeTypeEnum): keyof typeof PROMPT_NODES_ICONS {
    switch (nodeType) {
      case NodeTypeEnum.gate:
        return 'gate'
      case NodeTypeEnum.input:
        return 'input'
      case NodeTypeEnum.output:
        return 'output'
      case NodeTypeEnum.processor:
        return 'cpu'
      default:
        throw new Error('Invalid node type')
    }
  }

  private getNodeIconColorByNodeType(nodeType: NodeTypeEnum) {
    switch (nodeType) {
      case NodeTypeEnum.gate:
        return 'var(--p-badge-success-background)'
      case NodeTypeEnum.input:
        return 'var(--p-primary-color)'
      case NodeTypeEnum.output:
        return 'var(--p-primary-color)'
      case NodeTypeEnum.processor:
        return 'var(--p-badge-warn-background)'
      default:
        throw new Error('Invalid node type')
    }
  }

  private getFieldHandlePosition(nodeType: NodeTypeEnum, inputVariant: FieldVariant) {
    if (nodeType === NodeTypeEnum.gate) {
      return inputVariant === 'condition' ? Position.Right : Position.Left
    } else if (nodeType === NodeTypeEnum.processor) {
      return inputVariant === 'input' ? Position.Left : Position.Right
    } else if (nodeType === NodeTypeEnum.input) {
      return Position.Right
    } else if (nodeType === NodeTypeEnum.output) {
      return Position.Left
    } else {
      throw new Error('Invalid node type')
    }
  }
}

export const promptFusionService = new PromptFusionServiceClass()
