import type { ModelGraphData, WeightsSummary } from '@luml/experiments'
import type { Model } from '@/store/experiments/experiments.interface'

export type ModelCardZip = ArrayBuffer

export interface ModelDetails extends Model {
  /** Absolute path of the `.luml` file; null when the file viewer cannot show it. */
  file_path: string | null
  has_graph: boolean
}

export interface ModelGraphResponse {
  model_graph: ModelGraphData
  weights_summary: WeightsSummary | null
}
