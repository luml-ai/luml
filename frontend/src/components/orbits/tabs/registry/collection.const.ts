import { OrbitCollectionTypeEnum } from '@/lib/api/orbit-collections/interfaces'
import { CircuitBoard, FileChartColumn, FlaskConical, Package, Puzzle } from '@lucide/vue'

export const COLLECTION_TYPE_OPTIONS = [
  { label: 'Model', value: OrbitCollectionTypeEnum.model, disabled: false },
  { label: 'Dataset', value: OrbitCollectionTypeEnum.dataset, disabled: false },
  { label: 'Experiment', value: OrbitCollectionTypeEnum.experiment, disabled: false },
  { label: 'Skill', value: OrbitCollectionTypeEnum.skill, disabled: false },
  { label: 'Mixed', value: OrbitCollectionTypeEnum.mixed, disabled: false },
]

export const COLLECTION_TYPE_CONFIG = {
  [OrbitCollectionTypeEnum.model]: {
    label: 'Model',
    icon: CircuitBoard,
  },
  [OrbitCollectionTypeEnum.dataset]: {
    label: 'Dataset',
    icon: FileChartColumn,
  },
  [OrbitCollectionTypeEnum.experiment]: {
    label: 'Experiment',
    icon: FlaskConical,
  },
  [OrbitCollectionTypeEnum.skill]: {
    label: 'Skill',
    icon: Puzzle,
  },
  [OrbitCollectionTypeEnum.mixed]: {
    label: 'Mixed',
    icon: Package,
  },
}
