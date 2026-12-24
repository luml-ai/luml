import { Model } from '@fnnx-ai/web'
import {
  type ClassificationMetrics,
  type RegressionMetrics,
  type TabularMetrics,
  type ForecastingMetrics,
  type ForecastingModelConfig,
  type ForecastingChart,
} from '../data-processing/interfaces'
import type { Manifest, MetaEntry, Var } from '@fnnx-ai/common/dist/interfaces'
import { fixNumber, getFormattedMetric, toPercent } from '@/helpers/helpers'
import type { ModelGraphData, WeightsSummary } from '@luml/experiments'
import type { ModelDownloader } from '../bucket-service'
import type { FileIndex } from '../api/artifacts/interfaces'

export enum FNNX_PRODUCER_TAGS_METADATA_ENUM {
  contains_classification_metrics_v1 = 'falcon.beastbyte.ai::tabular_classification_metrics:v1',
  contains_regression_metrics_v1 = 'falcon.beastbyte.ai::tabular_regression_metrics:v1',
  contains_registry_metricss_v1 = 'dataforce.studio::registry_metrics:v1',
  contains_prompt_fusion_v1 = 'dataforce.studio/prompt-fusion::graph_fe_def:v1',
  contains_forecasting_metrics_v1 = 'dataforce.studio::forecasting_metrics:v1',
  contains_forecasting_chart_v1 = 'dataforce.studio::forecasting_chart:v1',
}

export enum FNNX_PRODUCER_TAGS_MANIFEST_ENUM {
  tabular_classification_v1 = 'dataforce.studio::tabular_classification:v1',
  tabular_regression_v1 = 'dataforce.studio::tabular_regression:v1',
  prompt_optimization_v1 = 'dataforce.studio::prompt_optimization:v1',
  forecasting_v1 = 'dataforce.studio::forecasting:v1',
}

export enum FNNX_VARIABLES_TAGS_ENUM {
  runtime_secret_v1 = 'dataforce.studio::runtime_secret:v1',
}

export const SECRET_TAGS = [FNNX_VARIABLES_TAGS_ENUM.runtime_secret_v1]

class FnnxServiceClass {
  async createModelFromFile(file: File) {
    const allowedExtensions = ['.fnnx', '.pyfnx', '.dfs', '.luml']
    if (!allowedExtensions.some((ext) => file.name.endsWith(ext))) {
      throw new Error('Incorrect file format')
    }
    const buffer = await file.arrayBuffer()
    return Model.fromBuffer(buffer)
  }

  getRegistryMetrics(model: Model) {
    // extract the metrics to be used in the registry
    const tag = this.getTypeTag(model.getManifest())
    if (tag) {
      switch (tag) {
        case FNNX_PRODUCER_TAGS_MANIFEST_ENUM.tabular_classification_v1:
        case FNNX_PRODUCER_TAGS_MANIFEST_ENUM.tabular_regression_v1:
          const tabularMetrics = this.getTabularMetrics(model.getMetadata())
          const tabularEvalMetrics =
            tabularMetrics.performance.eval_holdout || tabularMetrics.performance.eval_cv || {}
          return Object.fromEntries(
            Object.entries(tabularEvalMetrics).filter(([key]) => key !== 'N_SAMPLES'),
          )
      }
    }
    const customMetrics = this.getMetadataByTag(model.getMetadata(), [
      FNNX_PRODUCER_TAGS_METADATA_ENUM.contains_registry_metricss_v1,
    ])
    if (customMetrics) {
      return customMetrics.metrics || {}
    }
    return {}
  }

  getMetadataByTag(metaArray: Array<MetaEntry>, availableTags: FNNX_PRODUCER_TAGS_METADATA_ENUM[]) {
    // extracts the first available metadata entry that a metadata tag
    for (const meta of metaArray) {
      const tag = meta.producer_tags?.find((tag) =>
        availableTags.includes(tag as FNNX_PRODUCER_TAGS_METADATA_ENUM),
      )
      if (tag) return meta.payload
    }
    return null
  }

  getTabularMetrics(metadata: Array<MetaEntry>) {
    const availableTags = [
      FNNX_PRODUCER_TAGS_METADATA_ENUM.contains_classification_metrics_v1,
      FNNX_PRODUCER_TAGS_METADATA_ENUM.contains_regression_metrics_v1,
    ]
    return this.getMetadataByTag(metadata, availableTags)?.metrics || null
  }

  getPromptOptimizationData(metadata: Array<MetaEntry>): unknown {
    const availableTags = [FNNX_PRODUCER_TAGS_METADATA_ENUM.contains_prompt_fusion_v1]
    return this.getMetadataByTag(metadata, availableTags)
  }

  getForecastingData(
    metadata: Array<MetaEntry>,
  ): { metrics: ForecastingMetrics; model_config: ForecastingModelConfig } | null {
    const availableTags = [FNNX_PRODUCER_TAGS_METADATA_ENUM.contains_forecasting_metrics_v1]
    return this.getMetadataByTag(metadata, availableTags) as {
      metrics: ForecastingMetrics
      model_config: ForecastingModelConfig
    } | null
  }

  getForecastingChart(metadata: Array<MetaEntry>): ForecastingChart | null {
    const availableTags = [FNNX_PRODUCER_TAGS_METADATA_ENUM.contains_forecasting_chart_v1]
    return this.getMetadataByTag(metadata, availableTags) as ForecastingChart | null
  }

  // Formatted [MAE, RMSE, MAPE, R2] row matching getMetricsCards(forecasting_v1) titles.
  getForecastingMetricsRow(metrics: ForecastingMetrics): string[] {
    return [metrics.MAE, metrics.RMSE, metrics.MAPE, metrics.R2].map((value) =>
      value === null || value === undefined ? '—' : getFormattedMetric(value),
    )
  }

  getTypeTag(manifest: Manifest) {
    // extracts the extract tag that is used to determine the type of the model
    const availableTags = Object.values(FNNX_PRODUCER_TAGS_MANIFEST_ENUM)
    const tag = (manifest.producer_tags as FNNX_PRODUCER_TAGS_MANIFEST_ENUM[]).find((tag) =>
      availableTags.includes(tag as FNNX_PRODUCER_TAGS_MANIFEST_ENUM),
    )
    return tag || null
  }

  getTop5TabularFeatures(metrics: TabularMetrics) {
    return (
      metrics.permutation_feature_importance_train.importances
        .filter((item, index) => index < 5)
        .map((feature) => ({
          ...feature,
          scaled_importance: Math.round(feature.scaled_importance * 100),
        })) || []
    )
  }

  getTabularTotalScore(metrics: TabularMetrics) {
    if (metrics.performance.eval_cv) {
      return toPercent(metrics.performance.eval_cv.SC_SCORE)
    } else if (metrics.performance.eval_holdout) {
      return toPercent(metrics.performance.eval_holdout.SC_SCORE)
    } else {
      return 0
    }
  }

  prepareTabularMetrics(
    metrics: ClassificationMetrics | RegressionMetrics,
    tag: FNNX_PRODUCER_TAGS_MANIFEST_ENUM,
  ) {
    if (tag === FNNX_PRODUCER_TAGS_MANIFEST_ENUM.tabular_classification_v1) {
      return this.getClassificationMetricsV1(metrics as ClassificationMetrics)
    } else if (tag === FNNX_PRODUCER_TAGS_MANIFEST_ENUM.tabular_regression_v1) {
      return this.getRegressionMetricsV1(metrics as RegressionMetrics)
    } else {
      return []
    }
  }

  getClassificationMetricsV1(metrics: ClassificationMetrics) {
    return [
      fixNumber(metrics.ACC, 2),
      fixNumber(metrics.PRECISION, 2),
      fixNumber(metrics.RECALL, 2),
      fixNumber(metrics.F1, 2),
    ]
  }

  getRegressionMetricsV1(metrics: RegressionMetrics) {
    return [
      getFormattedMetric(metrics.MSE),
      getFormattedMetric(metrics.RMSE),
      getFormattedMetric(metrics.MAE),
      getFormattedMetric(metrics.R2),
    ]
  }

  isTabularTag(tag: FNNX_PRODUCER_TAGS_MANIFEST_ENUM) {
    return [
      FNNX_PRODUCER_TAGS_MANIFEST_ENUM.tabular_classification_v1,
      FNNX_PRODUCER_TAGS_MANIFEST_ENUM.tabular_regression_v1,
    ].includes(tag)
  }

  isPromptOptimizationTag(tag: FNNX_PRODUCER_TAGS_MANIFEST_ENUM) {
    return [FNNX_PRODUCER_TAGS_MANIFEST_ENUM.prompt_optimization_v1].includes(tag)
  }

  isForecastingTag(tag: FNNX_PRODUCER_TAGS_MANIFEST_ENUM) {
    return [FNNX_PRODUCER_TAGS_MANIFEST_ENUM.forecasting_v1].includes(tag)
  }

  findHtmlCard(fileIndex: FileIndex) {
    const regex =
      /meta_artifacts\/dataforce\.studio~c~~c~[^/]+~c~v1~~et~~.+?\/(?:model_card|dataset_card)\.zip$|^card\.zip$/
    return Object.keys(fileIndex).find((file) => regex.test(file))
  }

  getModelMetadataFileName(fileIndex: FileIndex) {
    if (fileIndex['meta.json']) return 'meta.json'
    return null
  }

  async readWeightsSummary(
    downloader: ModelDownloader,
    index: FileIndex,
    size: number,
    signal: AbortSignal,
  ): Promise<(WeightsSummary & { graph?: ModelGraphData }) | undefined> {
    async function read(name: string) {
      const range = index[name]
      if (!range?.[1] || !FnnxService.isValidAttachmentsIndex({ [name]: range }, size)) return
      return downloader.getFileFromBucket<unknown>(index, name, false, 0, signal)
    }

    // Last tagged entry wins, with sidecars ordered after meta.json.
    const files = Object.keys(index)
      .filter((name) => /^meta-[^/]+\.json$/.test(name))
      .sort()
      .reverse()
    let summaryPath: string | undefined
    let graphPath: string | undefined
    const hasGraph = Object.keys(index).some((name) => name.endsWith('/model_graph.json'))
    for (const file of [...files, 'meta.json']) {
      const entries = await read(file)
      if (!Array.isArray(entries)) continue
      for (const entry of entries.reverse()) {
        const id = entry?.id
        if (
          typeof id !== 'string' ||
          ['', '.', '..'].includes(id) ||
          id.includes('/') ||
          !Array.isArray(entry.producer_tags)
        )
          continue
        if (entry.producer_tags.includes('luml.ai::weights_summary:v1'))
          summaryPath ??= `meta_artifacts/${id}/weights_summary.json`
        if (entry.producer_tags.includes('luml.ai::model_graph:v1'))
          graphPath ??= `meta_artifacts/${id}/model_graph.json`
      }
      if (summaryPath && (graphPath || !hasGraph)) break
    }
    if (!summaryPath) return
    const data = (await read(summaryPath)) as WeightsSummary | undefined
    const natural = (n: number) => Number.isSafeInteger(n) && n >= 0
    if (
      !(
        Array.isArray(data?.layers) &&
        data.layers.every(
          (layer) =>
            typeof layer?.name === 'string' &&
            natural(layer.parameters) &&
            Array.isArray(layer.shape) &&
            layer.shape.every(natural) &&
            Array.isArray(layer.counts) &&
            layer.counts.length > 0 &&
            layer.counts.every(natural) &&
            [layer.min, layer.max, layer.mean, layer.std].every(
              (n) => n === null || Number.isFinite(n),
            ) &&
            (layer.std === null || layer.std >= 0),
        )
      )
    )
      return

    const summary: WeightsSummary & { graph?: ModelGraphData } = { layers: data.layers }
    if (!graphPath) return summary
    // A missing or unreadable optional graph must leave the layer table usable.
    const graph = (await read(graphPath).catch(() => undefined)) as ModelGraphData | undefined
    if (!Array.isArray(graph?.nodes) || !graph.nodes.length || !Array.isArray(graph.edges))
      return summary
    const ids = new Set<string>()
    for (const node of graph.nodes) {
      if (
        typeof node?.id !== 'string' ||
        !node.id ||
        ids.has(node.id) ||
        typeof node.type !== 'string' ||
        !node.type ||
        (node.module !== undefined && typeof node.module !== 'string') ||
        (node.scope !== undefined && typeof node.scope !== 'string')
      )
        return summary
      ids.add(node.id)
    }
    if (
      graph.modules !== undefined &&
      (!graph.modules ||
        typeof graph.modules !== 'object' ||
        Array.isArray(graph.modules) ||
        Object.values(graph.modules).some((name) => typeof name !== 'string'))
    )
      return summary
    if (
      graph.edges.every(
        (edge) =>
          ids.has(edge?.from) &&
          ids.has(edge.to) &&
          (edge.shape === undefined || (Array.isArray(edge.shape) && edge.shape.every(natural))),
      )
    )
      summary.graph = graph
    return summary
  }

  findExperimentSnapshotArchiveName(fileIndex: FileIndex) {
    const regex =
      /meta_artifacts\/dataforce\.studio~c~~c~experiment_snapshot~c~v[12]~~et~~[^/]+\/exp\.db(\.zip)?$|^exp\.db(\.zip)?$/
    return Object.keys(fileIndex).find((file) => regex.test(file))
  }

  hasAttachments(attachmentsIndex: FileIndex) {
    return Object.entries(attachmentsIndex).some(
      ([path, [, size]]) => size > 0 && !path.endsWith('/'),
    )
  }

  isValidAttachmentsIndex(value: unknown, archiveSize: number): value is FileIndex {
    if (!value || typeof value !== 'object' || Array.isArray(value)) return false
    if (!Number.isSafeInteger(archiveSize) || archiveSize < 0) return false

    return Object.entries(value).every(([path, range]) => {
      if (!path || !Array.isArray(range) || range.length !== 2) return false
      const [offset, size] = range
      return (
        Number.isSafeInteger(offset) &&
        Number.isSafeInteger(size) &&
        offset >= 0 &&
        size >= 0 &&
        Number.isSafeInteger(offset + size) &&
        offset + size <= archiveSize
      )
    })
  }

  findAttachmentsTarPath(fileIndex: FileIndex) {
    const regex =
      /meta_artifacts\/dataforce\.studio~c~~c~experiment_snapshot~c~v[12]~~et~~[^/]+\/attachments\.tar$|^attachments\.tar$/
    return Object.keys(fileIndex).find((path) => regex.test(path))
  }

  findAttachmentsIndexPath(fileIndex: FileIndex) {
    const regex =
      /meta_artifacts\/dataforce\.studio~c~~c~experiment_snapshot~c~v[12]~~et~~[^/]+\/attachments\.index\.json$|^attachments\.index\.json$/
    return Object.keys(fileIndex).find((path) => regex.test(path))
  }

  getDynamicAttributes(manifest: Manifest) {
    const secrets: Var[] = []
    const notSecrets: Var[] = []
    manifest.dynamic_attributes.forEach((attribute) => {
      const isSecret = attribute.tags?.find((tag) =>
        SECRET_TAGS.includes(tag as FNNX_VARIABLES_TAGS_ENUM),
      )
      if (isSecret) {
        secrets.push(attribute)
      } else {
        notSecrets.push(attribute)
      }
    })
    return { secrets, notSecrets }
  }

  getEnvVars(manifest: Manifest) {
    const secrets: Var[] = []
    const notSecrets: Var[] = []
    manifest.env_vars.forEach((attribute) => {
      const isSecret = attribute.tags?.find((tag) =>
        SECRET_TAGS.includes(tag as FNNX_VARIABLES_TAGS_ENUM),
      )
      if (isSecret) {
        secrets.push(attribute)
      } else {
        notSecrets.push(attribute)
      }
    })
    return { secrets, notSecrets }
  }
}

export const FnnxService = new FnnxServiceClass()
