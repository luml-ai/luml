import type { CellTabContent, TableBlock } from '@/components/CellOutputTabContent/preview'

/** The table of an output that is one table only; null for anything else. */
export function singleTable(content: CellTabContent): TableBlock | null {
  if (content.status !== 'ready' || content.blocks.length !== 1) return null
  const [block] = content.blocks
  return block?.block === 'table' ? block : null
}
