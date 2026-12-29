import { ArtifactTypeEnum } from '@/lib/api/artifacts/interfaces'
import { CircuitBoard, FlaskConical, FileChartColumn, Puzzle } from '@lucide/vue'

/**
 * Identifier of the Vue Flow instance shared by the lineage store, the canvas
 * and the toolbar. Vue Flow shares an instance across components only through
 * an explicit id; without it every mount of the canvas would create its own
 * instance and the store's edits would never reach it.
 */
export const LINEAGE_FLOW_ID = 'lineage'

export const LINEAGE_NODE_ICONS = {
  [ArtifactTypeEnum.model]: {
    icon: CircuitBoard,
    color: 'var(--p-badge-secondary-color)',
  },
  [ArtifactTypeEnum.experiment]: {
    icon: FlaskConical,
    color: 'var(--p-badge-info-background)',
  },
  [ArtifactTypeEnum.dataset]: {
    icon: FileChartColumn,
    color: '#F97316',
  },
  [ArtifactTypeEnum.skill]: {
    icon: Puzzle,
    color: 'var(--p-badge-secondary-color)',
  },
}
