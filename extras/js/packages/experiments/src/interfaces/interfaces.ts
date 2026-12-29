import type { EvalMedia } from '@/components/evals/evalMedia'
import type {
  AddAnnotationPayload,
  Annotation,
  AnnotationSummary,
  UpdateAnnotationPayload,
} from '@/components/annotations/annotations.interface'
import type { Trace } from '@/providers/ExperimentSnapshotApiProvider.interface'
import type { SnapshotDatabase as Database } from '../providers/snapshot-source/SnapshotDatabase'
import type {
  ExperimentMetricCatalog,
  DistributionPoint,
  MediaItem,
  ExperimentResult,
  ExperimentSnapshotStatus,
  MetricBucketsRequest,
  MetricBucketsResponse,
  MetricCatalogsRequest,
  ReadCallOptions,
} from '../metric-buckets/types'

export interface ExperimentSnapshotProvider {
  init: (data: any) => Promise<unknown>

  getDistributionPoints?: (
    key: string,
    modelIds: string[],
    signal?: AbortSignal,
  ) => Promise<ExperimentResult<DistributionPoint[]>[]>
  getMediaItems?: (
    key: string,
    modelIds: string[],
    signal?: AbortSignal,
  ) => Promise<ExperimentResult<MediaItem[]>[]>
  readAttachment?: (modelId: string, path: string) => Promise<Blob>

  getDynamicMetricsNames: (signal?: AbortSignal) => Promise<string[]>

  getDynamicMetricData: (
    metricName: string,
    signal?: AbortSignal,
  ) => Promise<ExperimentSnapshotDynamicMetric[]>

  /** Revision, transport and read status of every loaded experiment. */
  getExperimentStatuses: (
    signal?: AbortSignal,
    options?: ReadCallOptions,
  ) => Promise<ExperimentSnapshotStatus[]>

  /**
   * Calls `listener` when a read changed the statuses without being asked for them: it left
   * out an experiment of a comparison whose storage failed, or read it again. Returns the
   * unsubscribe. Optional: a provider whose statuses change only with its catalogs has none.
   */
  onStatusesChanged?: (listener: () => void) => () => void

  /** Metadata only: per experiment the revision, stored bucket levels and per-metric summary. */
  getMetricCatalogs: (
    request?: MetricCatalogsRequest,
    signal?: AbortSignal,
    options?: ReadCallOptions,
  ) => Promise<ExperimentResult<ExperimentMetricCatalog>[]>

  getMetricBuckets: (
    request: MetricBucketsRequest,
    signal?: AbortSignal,
    options?: ReadCallOptions,
  ) => Promise<ExperimentResult<MetricBucketsResponse>[]>

  getStaticParamsList: (signal?: AbortSignal) => Promise<ExperimentSnapshotStaticParams[]>

  getEvalsColumns: (datasetId: string, signal?: AbortSignal) => Promise<TypedEvalsColumns>

  getTraceSpans: (modelId: string, traceId: string) => Promise<SpansListType>

  /** Payload fields of one span, for spans returned with `payloadLoaded: false`. */
  getSpanPayload: (modelId: string, traceId: string, spanId: string) => Promise<SpanPayload>

  buildSpanTree: (spans: Omit<TraceSpan, 'children'>[]) => Promise<TraceSpan[]>

  getTraceId: (params: SpansParams) => Promise<any>

  getUniqueDatasetsIds: () => Promise<string[]>

  getNextEvalsByDatasetId: (params: GetEvalsByDatasetParams) => Promise<EvalsInfo[]>

  getFreshEvalsByDatasetId: (params: GetEvalsByDatasetParams) => Promise<EvalsInfo[]>

  getAllDatasetEvals: (params: Omit<GetEvalsByDatasetParams, 'limit'>) => Promise<EvalsInfo[]>

  resetEvalsDatasetsRequestParams: () => Promise<void>

  getBatchExperimentEvals: (
    params: GetBatchExperimentEvalsParams,
  ) => Promise<{ items: EvalsInfo[]; cursor: string | null }>

  resetDatasetPage: (datasetId: string) => Promise<void>

  getDatasetAverageScores: (
    datasetId: string,
    search?: string,
    filters?: string[],
  ) => Promise<ModelScores[]>

  createEvalAnnotation?: (
    artifactId: string,
    datasetId: string,
    evalId: string,
    data: AddAnnotationPayload,
  ) => Promise<Annotation>

  updateEvalAnnotation?: (
    artifactId: string,
    annotationId: string,
    data: UpdateAnnotationPayload,
  ) => Promise<Annotation>

  getEvalAnnotations: (
    artifactId: string,
    datasetId: string,
    evalId: string,
  ) => Promise<Annotation[]>

  deleteEvalAnnotation?: (artifactId: string, annotationId: string) => Promise<void>

  createSpanAnnotation?: (
    artifactId: string,
    traceId: string,
    spanId: string,
    data: AddAnnotationPayload,
  ) => Promise<Annotation>

  updateSpanAnnotation?: (
    artifactId: string,
    annotationId: string,
    data: UpdateAnnotationPayload,
  ) => Promise<Annotation>

  deleteSpanAnnotation?: (artifactId: string, annotationId: string) => Promise<void>

  getEvalsDatasetAnnotationsSummary: (datasetId: string) => Promise<AnnotationSummary>

  getTraces: (params: GetTracesParams) => Promise<Trace[]>

  getFreshTraces: (params: GetTracesParams) => Promise<Trace[]>

  getAllTraces: (params: Omit<GetTracesParams, 'limit'>) => Promise<Trace[]>

  resetTracesRequestParams: (artifactId?: string) => Promise<void>

  getEvalById: (artifactId: string, evalId: string) => Promise<EvalsInfo>

  getSpanAnnotations: (artifactId: string, traceId: string, spanId: string) => Promise<Annotation[]>

  getTracesAnnotationSummary: (artifactId: string) => Promise<AnnotationSummary>

  getTracesColumns: (artifactId: string) => Promise<TypedTracesColumns>

  validateEvalsFilter: (filters: string[]) => Promise<ValidateResponseItem[]>

  validateTracesFilter: (filters: string[]) => Promise<ValidateResponseItem[]>
}

export type GetDynamicMetricsListResult = Record<string, ExperimentSnapshotDynamicMetric[]>

export interface ExperimentSnapshotStaticParams extends Record<string, unknown> {
  modelId: string
}

export type ExperimentSnapshotDynamicMetrics = Record<string, ExperimentSnapshotDynamicMetric>

export interface ExperimentSnapshotDynamicMetric {
  x: number[]
  y: number[]
  modelId: string
  aggregated: boolean
}

export type EvalsDatasets = Record<string, EvalsInfo[]>

export interface EvalsInfo {
  id: string
  dataset_id: string
  inputs: Record<string, string | number | EvalMedia>
  outputs: Record<string, string | number | EvalMedia>
  refs: Record<string, string | number | EvalMedia>
  scores: Record<string, string | number>
  metadata: Record<string, string | number>
  modelId: string
  annotations: AnnotationSummary | null
}

export interface ModelSnapshot {
  modelId: string
  database: Database
}

export interface ModelInfo {
  name: string
  color: string
}

export type ModelsInfo = Record<string, ModelInfo>

export interface ScoreInfo {
  name: string
  value: number
}

export interface ModelScores {
  modelId: string
  scores: ScoreInfo[]
}

export interface SpansParams {
  modelId: string
  datasetId: string
  evalId: string
}

export interface TraceSpan {
  trace_id: string
  span_id: string
  parent_span_id: string | null
  name: string
  kind: number
  start_time_unix_nano: number
  end_time_unix_nano: number
  status_code: number | null
  status_message: string | null
  attributes: string
  events: string | null
  links: string | null
  children: TraceSpan[]
  dfs_span_type: SpanTypeEnum | null
  annotation_count: number | null
  /** False when the provider left out attributes, events, links and status_message. */
  payloadLoaded: boolean
}

export type SpanPayload = Pick<TraceSpan, 'attributes' | 'events' | 'links' | 'status_message'>

export enum SpanTypeEnum {
  DEFAULT = 0,
  CHAT = 1,
  AGENT = 2,
  TOOL = 3,
  EMBEDDER = 4,
  RERANKER = 5,
}

export type EvalsListType = Record<string, EvalsInfo[]> | null

export type SpansListType = Omit<TraceSpan, 'children'>[] | null

export interface BaseTraceInfo {
  traceId: string
  count: number
  minTime: number | null
  maxTime: number | null
  tree: TraceSpan[]
}

export interface EvalTraceInfo extends BaseTraceInfo {
  modelId: string
  datasetId: string
  evalId: string
}

export interface GetEvalsByDatasetParams {
  limit?: number
  sort_by: string
  order: 'asc' | 'desc'
  dataset_id: string
  search: string
  filters: string[]
}

export interface GetTracesParams {
  limit: number
  sort_by: 'created_at' | 'execution_time' | 'span_count'
  order: 'asc' | 'desc'
  search: string
  filters: string[]
}

export interface TypedColumnInfo {
  name: string
  type: 'string' | 'number' | 'boolean' | 'unknown'
}

export interface TypedTracesColumns {
  attributes: TypedColumnInfo[]
  annotations_feedback: TypedColumnInfo[]
  annotations_expectations: TypedColumnInfo[]
}

export interface TypedEvalsColumns {
  inputs: TypedColumnInfo[]
  outputs: TypedColumnInfo[]
  refs: TypedColumnInfo[]
  scores: TypedColumnInfo[]
  metadata: TypedColumnInfo[]
  annotations_feedback: TypedColumnInfo[]
  annotations_expectations: TypedColumnInfo[]
}

export interface ValidateResponseItem {
  valid: boolean
  error: string | null
}

export interface GetBatchExperimentEvalsParams {
  experiment_ids: string[]
  score?: string
  order?: 'asc' | 'desc'
  limit?: number
  cursor?: string | null
  dataset_id?: string
  search?: string
  filters?: string[]
}
