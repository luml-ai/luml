import type { MetricCatalogWire } from '@luml/experiments'
import type {
  AssetTracker,
  FileBlock,
  ImageBlock,
  MarkdownBlock,
  PreviewBlock,
  TableBlock,
} from '@/api/slices/workspace/workspace.interface'
import type { CellTabContent } from '@/composables/useCellTabs'
import type { KvValue, PreviewSection } from './preview.helpers'

export interface CellChartProps {
  section: Extract<PreviewSection, { kind: 'lines' | 'bars' }>
  hidden: Set<number>
  smoothing?: number
  byTime?: boolean
}

export interface CellChartFilterProps {
  metrics: { name: string; color: string }[]
}

export interface CellFileBlockProps {
  block: FileBlock
}

export interface CellKeyValueBlockProps {
  entries: [string, KvValue][]
  limit?: number | null
}

export interface CellMarkdownBlockProps {
  block: MarkdownBlock
}

export interface CellOutputTabContentProps {
  fill?: boolean
  content: CellTabContent
  compact?: boolean
  slug?: string
  /** The output shown, so a table can fetch rows past its preview. */
  output?: string
}

export interface CellPlotImageProps {
  block: ImageBlock
}

export interface CellPreviewBlocksProps {
  fill?: boolean
  blocks: PreviewBlock[]
  experimentId?: string
  catalog?: MetricCatalogWire
  unavailable?: string
  tracker?: Pick<AssetTracker, 'group_id' | 'group'> | null
  truncated: boolean
  compact?: boolean
  slug?: string
  output?: string
}

export interface CellTableBlockProps {
  fill?: boolean
  block: TableBlock
  slug?: string
  output?: string
}
