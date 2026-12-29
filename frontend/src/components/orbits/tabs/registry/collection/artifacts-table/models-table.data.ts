import { ArtifactStatusEnum, ArtifactTypeEnum } from '@/lib/api/artifacts/interfaces'
import { CircuitBoard, FileChartColumn, FlaskConical, Puzzle } from '@lucide/vue'

export const STATUS_TAGS_CONFIG = {
  [ArtifactStatusEnum.deletion_failed]: {
    severity: 'danger',
    text: 'Deletion failed',
  },
  [ArtifactStatusEnum.pending_deletion]: {
    severity: 'warn',
    text: 'Pending deletions',
  },
  [ArtifactStatusEnum.pending_upload]: {
    severity: 'warn',
    text: 'Pending upload',
  },
  [ArtifactStatusEnum.upload_failed]: {
    severity: 'danger',
    text: 'Upload failed',
  },
  [ArtifactStatusEnum.uploaded]: {
    severity: 'success',
    text: 'Uploaded',
  },
} as const

export const columnBodyStyle = 'white-space: nowrap; overflow:hidden; text-overflow: ellipsis;'

export const ARTIFACT_TYPE_TAGS_CONFIG = {
  [ArtifactTypeEnum.model]: {
    severity: 'secondary',
    text: 'Model',
    icon: CircuitBoard,
  },
  [ArtifactTypeEnum.experiment]: {
    severity: 'info',
    text: 'Experiment',
    icon: FlaskConical,
  },
  [ArtifactTypeEnum.dataset]: {
    severity: 'warn',
    text: 'Dataset',
    icon: FileChartColumn,
  },
  [ArtifactTypeEnum.skill]: {
    severity: 'secondary',
    text: 'Skill',
    icon: Puzzle,
  },
} as const

export const ARTIFACT_TYPE_OPTIONS = [
  {
    label: 'Model',
    value: ArtifactTypeEnum.model,
    icon: CircuitBoard,
    color: 'var(--p-tag-primary-color)',
  },
  {
    label: 'Experiment',
    value: ArtifactTypeEnum.experiment,
    icon: FlaskConical,
    color: 'var(--p-tag-secondary-color)',
  },
  {
    label: 'Dataset',
    value: ArtifactTypeEnum.dataset,
    icon: FileChartColumn,
    color: 'var(--p-tag-info-color)',
  },
  {
    label: 'Skill',
    value: ArtifactTypeEnum.skill,
    icon: Puzzle,
    color: 'var(--p-tag-primary-color)',
  },
]
