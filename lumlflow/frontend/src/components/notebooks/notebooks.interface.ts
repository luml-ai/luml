import type { CellStaleState, CellSummary } from '@/api/slices/workspace/workspace.interface'
import type { LucideIcon } from '@lucide/vue'

export type NotebookAssetType = 'graph' | 'model' | 'dataset' | 'experiment' | 'unknown'

export interface NotebookAssetInterface {
  id: string
  type: NotebookAssetType
  /** Every type the cell produces; `type` is only the primary one. */
  produces: NotebookAssetType[]
  name: string
  unmaterialized: boolean
  /** The last run failed, so nothing it declares is stored. */
  failed: boolean
}

export interface CellNodeData {
  asset: NotebookAssetInterface
  cell: CellSummary
}

export interface CellEdge {
  from: string
  to: string
  input: string
}

export type ViewMode = 'canvas' | 'notebook'

export interface ViewModeOption {
  label: string
  value: ViewMode
  icon: LucideIcon
}

export interface ReactivityOption {
  label: string
  value: 'lazy' | 'auto'
}

export interface NotebooksCanvasToolbarEmits {
  zoomIn: []
  zoomOut: []
  zoomChange: [value: number]
  resetLayout: []
  fullScreen: []
}

export interface NotebooksCanvasToolbarProps {
  canResetLayout: boolean
}

export interface SidebarTooltipPlugProps {
  tooltip: string
  label: string
  icon?: LucideIcon
}

export type NotebookHealthState = CellStaleState | 'running' | 'empty'

export interface NotebookHealthView {
  severity: 'success' | 'warn' | 'info' | 'danger' | 'secondary'
  label: string
  tooltip: string
  icon: LucideIcon
}

export interface CanvasPosition {
  x: number
  y: number
}

export interface CanvasLayoutSize {
  width: number
  height: number
}
