import { MonitoringFeature } from '@/lib/api/satellites/interfaces'
import { FnnxService } from '@/lib/fnnx/FnnxService'

const TABULAR_KIND_TAG = 'luml.ai::kind_tabular:v1'
const TABULAR_MONITORING_TAG = 'luml.ai::tabular_monitoring:v1'
const EXPRESS_PROFILE_TAG = 'reference_profile:v1'

const UNIVERSAL_FEATURES = [
  MonitoringFeature.runtime,
  MonitoringFeature.traces,
  MonitoringFeature.alerts,
]

const PROFILE_DEPENDENT_FEATURES = new Set([
  MonitoringFeature.data_quality,
  MonitoringFeature.feature_drift,
  MonitoringFeature.output_drift,
  MonitoringFeature.multivariate_drift,
])

const FEATURE_LABELS: Record<MonitoringFeature, string> = {
  [MonitoringFeature.runtime]: 'Runtime',
  [MonitoringFeature.traces]: 'Traces',
  [MonitoringFeature.alerts]: 'Alerts',
  [MonitoringFeature.data_quality]: 'Data quality',
  [MonitoringFeature.feature_drift]: 'Feature drift',
  [MonitoringFeature.output_drift]: 'Output drift',
  [MonitoringFeature.multivariate_drift]: 'Multivariate drift',
}

export interface MonitoringHint {
  sectionLabels: string[]
  profileHint: string | null
}

export function getMonitoringHint(
  producerTags: readonly string[],
  advertisedFeatures: readonly MonitoringFeature[],
): MonitoringHint {
  const isExpressTabular = producerTags.some(FnnxService.isTabularTag)
  const hasSupportedProfile =
    producerTags.includes(TABULAR_MONITORING_TAG) ||
    (isExpressTabular && producerTags.includes(EXPRESS_PROFILE_TAG))
  const features = hasSupportedProfile
    ? [
        ...UNIVERSAL_FEATURES,
        ...advertisedFeatures.filter((feature) => PROFILE_DEPENDENT_FEATURES.has(feature)),
      ]
    : UNIVERSAL_FEATURES

  let profileHint: string | null = null
  if (!hasSupportedProfile) {
    if (isExpressTabular) {
      profileHint = 'Retrain this model in Express to enable data quality and drift monitoring.'
    } else if (producerTags.includes(TABULAR_KIND_TAG)) {
      profileHint =
        'Repack this model with reference data to enable data quality and drift monitoring.'
    }
  }

  return {
    sectionLabels: [...new Set(features)].map((feature) => FEATURE_LABELS[feature]),
    profileHint,
  }
}
