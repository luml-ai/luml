import type { DetailedGroup, Group, UpdateGroupPayload } from '@/store/groups/groups.interface'
import type {
  GetExperimentsParams,
  GetExperimentTracesParams,
  GetGroupsParams,
  PaginatedResponse,
  UpdateModelPayload,
  CheckAuthResponse,
  GetExperimentEvalsParams,
  GetBatchExperimentEvalsParams,
  AverageScore,
  AddAnnotationPayload,
  UpdateAnnotationPayload,
  Annotation,
  AnnotationSummary,
  GetLumlCollectionsParams,
  UploadArtifactResponse,
  ValidateExperimentSearchResponse,
  TypedTracesColumns,
  TypedEvalsColumns,
  ValidateResponseItem,
} from './api.interface'
import { api } from './client'
import type {
  BatchEval,
  Eval,
  Experiment,
  ExperimentMetricHistory,
  RunStatus,
  Model,
  Span,
  Trace,
  TraceDetails,
  UpdateExperimentPayload,
} from '@/store/experiments/experiments.interface'
import qs from 'qs'
import type {
  MetricBucketsRequestWire,
  MetricBucketsWire,
  MetricCatalogWire,
  Rerun,
  DistributionPoint,
  MediaItem,
} from '@luml/experiments'
import type {
  CollectionInfo,
  OrbitInfo,
  OrganizationInfo,
  UploadArtifactPayload,
  UploadPreview,
} from '@/components/upload/upload.interface'
import { attachmentsApi } from './slices/attachments/attachments.api'
import { modelApi } from './slices/model/model.api'

export const apiService = {
  ...attachmentsApi,
  ...modelApi,

  getGroups: async (params: GetGroupsParams) => {
    const { data } = await api.get<PaginatedResponse<Group>>('/groups', { params })
    return data
  },

  getGroup: async (groupId: string) => {
    const { data } = await api.get<Group>(`/groups/${groupId}/details`)
    return data
  },

  updateGroup: async (groupId: string, payload: UpdateGroupPayload) => {
    const { data } = await api.patch<Group>(`/groups/${groupId}`, payload)
    return data
  },

  deleteGroup: async (groupId: string) => {
    const { data } = await api.delete<Group>(`/groups/${groupId}`)
    return data
  },

  getGroupById: async (groupId: string) => {
    const { data } = await api.get<DetailedGroup>(`/groups/${groupId}/details`)
    return data
  },

  getGroupsDynamicMetrics: async (groupIds: string[]) => {
    const { data } = await api.get<string[]>(`/groups/experiments/dynamic-metrics`, {
      paramsSerializer: (params) => qs.stringify(params, { arrayFormat: 'repeat' }),
      params: { group_ids: groupIds },
    })
    return data
  },

  getGroupsStaticParams: async (group_ids: string[]) => {
    const { data } = await api.get<string[]>(`/groups/experiments/static-params`, {
      params: { group_ids },
      paramsSerializer: (params) => qs.stringify(params, { arrayFormat: 'repeat' }),
    })
    return data
  },

  getExperiments: async (params: GetExperimentsParams) => {
    const { data } = await api.get<PaginatedResponse<Experiment>>(`/groups/experiments`, {
      params,
      paramsSerializer: (params) => qs.stringify(params, { arrayFormat: 'repeat' }),
    })
    return data
  },

  getExperiment: async (experimentId: string) => {
    const { data } = await api.get<Experiment>(`/experiments/${experimentId}`)
    return data
  },

  getReruns: async (experimentId: string) => {
    const { data } = await api.get<Rerun[]>(`/experiments/${experimentId}/reruns`)
    return data
  },

  getRunStatus: async (experimentId: string, signal: AbortSignal) => {
    const { data } = await api.get<RunStatus>(
      `/experiments/${encodeURIComponent(experimentId)}/run-status`,
      { signal, timeout: 30000 },
    )
    return data
  },

  updateExperiment: async (experimentId: string, payload: UpdateExperimentPayload) => {
    const { data } = await api.patch<Experiment>(`/experiments/${experimentId}`, payload)
    return data
  },

  deleteExperiment: async (experimentId: string) => {
    const { data } = await api.delete<Experiment>(`/experiments/${experimentId}`)
    return data
  },

  getExperimentMetricHistory: async (
    experimentId: string,
    metricKey: string,
    maxPoints: number = 1000,
    signal?: AbortSignal,
  ) => {
    const { data } = await api.get<ExperimentMetricHistory>(
      `/experiments/${experimentId}/metrics/${encodeURIComponent(metricKey)}`,
      { params: { max_points: maxPoints }, signal },
    )
    return data
  },

  getDistributionPoints: async (experimentId: string, key: string, signal?: AbortSignal) => {
    const { data } = await api.get<DistributionPoint[]>(
      `/experiments/${experimentId}/distributions`,
      {
        params: { key },
        signal,
      },
    )
    return data
  },

  getMediaItems: async (experimentId: string, key: string, signal?: AbortSignal) => {
    const { data } = await api.get<MediaItem[]>(`/experiments/${experimentId}/media`, {
      params: { key },
      signal,
    })
    return data
  },

  getExperimentMetricCatalog: async (experimentId: string, signal?: AbortSignal) => {
    const { data } = await api.get<MetricCatalogWire>(
      `/experiments/${experimentId}/metric-catalog`,
      { params: { order: 'logged' }, signal },
    )
    return data
  },

  getExperimentMetricBuckets: async (
    experimentId: string,
    body: MetricBucketsRequestWire,
    signal?: AbortSignal,
  ) => {
    const { data } = await api.post<MetricBucketsWire>(
      `/experiments/${experimentId}/metric-buckets`,
      body,
      { signal },
    )
    return data
  },

  getExperimentModels: async (experimentId: string) => {
    const { data } = await api.get<Model[]>(`/experiments/${experimentId}/models`)
    return data
  },

  getExperimentTraces: async (params: GetExperimentTracesParams) => {
    const { experiment_id, ...rest } = params
    const { data } = await api.get<PaginatedResponse<Trace>>(
      `/experiments/${experiment_id}/traces`,
      {
        params: rest,
        paramsSerializer: (params) => qs.stringify(params, { arrayFormat: 'repeat' }),
      },
    )
    return data
  },

  getAllExperimentTraces: async (params: GetExperimentTracesParams) => {
    const { experiment_id, ...rest } = params
    const { data } = await api.get<Trace[]>(`/experiments/${experiment_id}/traces/all`, {
      params: rest,
      paramsSerializer: (params) => qs.stringify(params, { arrayFormat: 'repeat' }),
    })
    return data
  },

  getTraceDetails: async (
    experimentId: string,
    traceId: string,
    options: { payloads?: boolean } = {},
  ) => {
    const url = `/experiments/${experimentId}/traces/${traceId}`
    const { data } =
      options.payloads === false
        ? await api.get<TraceDetails>(url, { params: { payloads: false } })
        : await api.get<TraceDetails>(url)
    return data
  },

  getSpan: async (experimentId: string, traceId: string, spanId: string) => {
    const { data } = await api.get<Span>(
      `/experiments/${experimentId}/traces/${traceId}/spans/${spanId}`,
    )
    return data
  },

  updateModel: async (modelId: string, payload: UpdateModelPayload) => {
    const { data } = await api.patch<Model>(`/models/${modelId}`, payload)
    return data
  },

  deleteModel: async (modelId: string) => {
    const { data } = await api.delete<void>(`/models/${modelId}`)
    return data
  },

  checkAuth: async () => {
    const { data } = await api.get<CheckAuthResponse>('/auth/status')
    return data
  },

  setApiKey: async (apiKey: string) => {
    const { data } = await api.post<void>('/auth/api-key', { api_key: apiKey })
    return data
  },

  getExperimentEvals: async (params: GetExperimentEvalsParams) => {
    const { experiment_id, ...rest } = params
    const { data } = await api.get<PaginatedResponse<Eval>>(`/experiments/${experiment_id}/evals`, {
      params: rest,
      paramsSerializer: (params) => qs.stringify(params, { arrayFormat: 'repeat' }),
    })
    return data
  },

  getBatchExperimentEvals: async (params: GetBatchExperimentEvalsParams) => {
    const { experiment_ids, ...rest } = params
    const { data } = await api.get<PaginatedResponse<BatchEval>>('/experiments/evals/compare', {
      params: { experiment_ids, ...rest },
      paramsSerializer: (p) => qs.stringify(p, { arrayFormat: 'repeat' }),
    })
    return data
  },

  getAllExperimentEvals: async (params: Omit<GetExperimentEvalsParams, 'limit'>) => {
    const { experiment_id, ...rest } = params
    const { data } = await api.get<Eval[]>(`/experiments/${experiment_id}/evals/all`, {
      params: rest,
      paramsSerializer: (params) => qs.stringify(params, { arrayFormat: 'repeat' }),
    })
    return data
  },

  getEvalById: async (experimentId: string, evalId: string) => {
    const { data } = await api.get<Eval>(`/experiments/${experimentId}/evals/${evalId}`)
    return data
  },

  getExperimentDatasetAverageScores: async (
    experimentId: string,
    datasetId: string,
    search?: string,
    filters?: string[],
  ): Promise<AverageScore[]> => {
    const { data } = await api.get<{ [name: string]: number }>(
      `/experiments/${experimentId}/evals/average-scores`,
      {
        params: { dataset_id: datasetId, search, filters },
        paramsSerializer: (params) => qs.stringify(params, { arrayFormat: 'repeat' }),
      },
    )
    return Object.entries(data).map(([name, value]) => ({ name, value }))
  },

  getExperimentUniqueDatasetsIds: async (experimentId: string) => {
    const { data } = await api.get<string[]>(`/experiments/${experimentId}/evals/dataset-ids`)
    return data
  },

  // --- Annotations ---

  createEvalAnnotation: async (
    experimentId: string,
    datasetId: string,
    evalId: string,
    payload: AddAnnotationPayload,
  ) => {
    const { data } = await api.post<Annotation>(
      `/experiments/${experimentId}/evals/${datasetId}/${evalId}/annotations`,
      payload,
    )
    return data
  },

  updateEvalAnnotation: async (
    experimentId: string,
    annotationId: string,
    payload: UpdateAnnotationPayload,
  ) => {
    const { data } = await api.patch<Annotation>(
      `/experiments/${experimentId}/eval-annotations/${annotationId}`,
      payload,
    )
    return data
  },

  getEvalAnnotations: async (experimentId: string, datasetId: string, evalId: string) => {
    const { data } = await api.get<Annotation[]>(
      `/experiments/${experimentId}/evals/${datasetId}/${evalId}/annotations`,
    )
    return data
  },

  deleteEvalAnnotation: async (experimentId: string, annotationId: string) => {
    const { data } = await api.delete<void>(
      `/experiments/${experimentId}/eval-annotations/${annotationId}`,
    )
    return data
  },

  getEvalAnnotationSummary: async (experimentId: string, datasetId: string) => {
    const { data } = await api.get<AnnotationSummary>(
      `/experiments/${experimentId}/evals/annotations/summary`,
      { params: { dataset_id: datasetId } },
    )
    return data
  },

  createSpanAnnotation: async (
    experimentId: string,
    traceId: string,
    spanId: string,
    payload: AddAnnotationPayload,
  ) => {
    const { data } = await api.post<Annotation>(
      `/experiments/${experimentId}/traces/${traceId}/spans/${spanId}/annotations`,
      payload,
    )
    return data
  },

  updateSpanAnnotation: async (
    experimentId: string,
    annotationId: string,
    payload: UpdateAnnotationPayload,
  ) => {
    const { data } = await api.patch<Annotation>(
      `/experiments/${experimentId}/span-annotations/${annotationId}`,
      payload,
    )
    return data
  },

  getSpanAnnotations: async (experimentId: string, traceId: string, spanId: string) => {
    const { data } = await api.get<Annotation[]>(
      `/experiments/${experimentId}/traces/${traceId}/spans/${spanId}/annotations`,
    )
    return data
  },

  deleteSpanAnnotation: async (experimentId: string, annotationId: string) => {
    const { data } = await api.delete<void>(
      `/experiments/${experimentId}/span-annotations/${annotationId}`,
    )
    return data
  },

  getTracesAnnotationSummary: async (experimentId: string) => {
    const { data } = await api.get<AnnotationSummary>(
      `/experiments/${experimentId}/traces/annotations/summary`,
    )
    return data
  },

  getLumlOrganizations: async () => {
    const { data } = await api.get<OrganizationInfo[]>(`/luml/organizations`)
    return data
  },

  getLumlOrbits: async (organizationId: string) => {
    const { data } = await api.get<OrbitInfo[]>(`/luml/orbits`, {
      params: { organization_id: organizationId },
    })
    return data
  },

  getLumlCollections: async (params: GetLumlCollectionsParams) => {
    const { cursor, ...rest } = params
    const { data } = await api.get<PaginatedResponse<CollectionInfo>>(`/luml/collections`, {
      params: { ...rest, start_after: cursor },
    })
    return data
  },

  previewUpload: async (params: Omit<UploadArtifactPayload, 'collection_id' | 'artifact'>) => {
    const { data } = await api.get<UploadPreview | null>('/luml/artifact/preview', { params })
    return data
  },

  uploadArtifact: async (payload: UploadArtifactPayload) => {
    const { data } = await api.post<UploadArtifactResponse>(`/luml/artifact`, payload)
    return data
  },

  validateExperimentSearch: async (query: string) => {
    const { data } = await api.post<ValidateExperimentSearchResponse>(
      `/groups/experiments/validate-search`,
      query,
    )
    return data
  },

  getTypedTracesColumns: async (experimentId: string) => {
    const { data } = await api.get<TypedTracesColumns>(
      `/experiments/${experimentId}/traces/typed-columns`,
    )
    return data
  },

  getTypedEvalsColumns: async (experimentId: string, datasetId: string) => {
    const { data } = await api.get<TypedEvalsColumns>(
      `/experiments/${experimentId}/evals/typed-columns`,
      { params: { dataset_id: datasetId } },
    )
    return data
  },

  validateEvalsFilter: async (filters: string[]) => {
    const { data } = await api.post<ValidateResponseItem[]>(
      `/experiments/evals/validate-filter`,
      filters,
    )
    return data
  },

  validateTracesFilter: async (filters: string[]) => {
    const { data } = await api.post<ValidateResponseItem[]>(
      `/experiments/traces/validate-filter`,
      filters,
    )
    return data
  },
}
