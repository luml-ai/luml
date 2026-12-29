import { ArtifactTypeEnum } from '@/lib/api/artifacts/interfaces'
import { CircuitBoard, FileChartColumn, FlaskConical, Puzzle } from '@lucide/vue'

export const ARTIFACT_TYPE_OPTIONS = [
  { label: 'Model', value: ArtifactTypeEnum.model },
  { label: 'Experiment', value: ArtifactTypeEnum.experiment },
  { label: 'Dataset', value: ArtifactTypeEnum.dataset },
  { label: 'Skill', value: ArtifactTypeEnum.skill },
]

export const TRACK_TYPE_CONFIG = {
  [ArtifactTypeEnum.model]: {
    label: 'Model',
    icon: CircuitBoard,
  },
  [ArtifactTypeEnum.experiment]: {
    label: 'Experiment',
    icon: FlaskConical,
  },
  [ArtifactTypeEnum.dataset]: {
    label: 'Dataset',
    icon: FileChartColumn,
  },
  [ArtifactTypeEnum.skill]: {
    label: 'Skill',
    icon: Puzzle,
  },
}

export const STAGE_TAG_SEVERITY = {
  Production: 'success',
  'Pre-Production': 'warn',
  Staging: 'warn',
} as const

export const getStageTagSeverity = (name: string) => {
  return STAGE_TAG_SEVERITY[name as keyof typeof STAGE_TAG_SEVERITY] || 'primary'
}
