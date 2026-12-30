import { MarkerType, Position, type Edge, type Node } from '@vue-flow/core'
import type { NotebookAsset, NotebookCellData } from '@/blocks/NotebookCell/cell'
import { buildEdges, edgeId, edgesLeadingTo, type CellEdge, type CellNodeData } from '@/blocks/NotebookCanvasView/canvas.helpers'

// Fork of blocks/NotebookCanvasView/canvas.helpers.ts (demo code: lumlflow canvas.helpers.ts
// `autoLayout`, `edgesOfCell` and NotebookCanvasView.vue `buildCanvasEdges`).

export interface CardSize {
  width: number
  height: number
}

// Space between levels (left to right) and between the cards of one level.
const GAP_X = 120
const GAP_Y = 48

// The app lays out by measured card sizes; the design estimates them like the card does.
export function cardSize(cell: NotebookCellData, sizes: Record<string, CardSize>): CardSize {
  const dragged = sizes[cell.slug]
  if (dragged) return dragged
  const wide = Object.values(cell.kinds).some((kind) => kind !== 'model')
  return { width: wide ? 880 : 640, height: 620 }
}

function buildLevels(cells: NotebookCellData[], edges: CellEdge[]): Map<string, number> {
  const parents = new Map<string, string[]>(cells.map((cell) => [cell.slug, []]))
  for (const edge of edges) parents.get(edge.to)?.push(edge.from)
  const levels = new Map<string, number>()
  function levelOf(slug: string, guard: Set<string>): number {
    const known = levels.get(slug)
    if (known !== undefined) return known
    if (guard.has(slug)) return 0
    guard.add(slug)
    const cellParents = parents.get(slug) ?? []
    const level = cellParents.length === 0 ? 0 : 1 + Math.max(...cellParents.map((parent) => levelOf(parent, guard)))
    levels.set(slug, level)
    return level
  }
  for (const cell of cells) levelOf(cell.slug, new Set())
  return levels
}

/** The selected cell's whole lineage: everything it was computed from and everything computed from it. */
export function edgesOfCell(edges: CellEdge[], slug: string | null): Set<string> {
  const lit = edgesLeadingTo(edges, slug)
  if (!slug) return lit
  const visited = new Set<string>()
  const pending = [slug]
  while (pending.length) {
    const current = pending.pop() as string
    if (visited.has(current)) continue
    visited.add(current)
    for (const edge of edges.filter((candidate) => candidate.from === current)) {
      lit.add(edgeId(edge))
      pending.push(edge.to)
    }
  }
  return lit
}

export function buildCanvas(
  cells: NotebookCellData[],
  assets: NotebookAsset[],
  selected: string | null,
  showAll: boolean,
  sizes: Record<string, CardSize>,
): { nodes: Node<CellNodeData>[]; edges: Edge[] } {
  const cellEdges = buildEdges(cells)
  const levels = buildLevels(cells, cellEdges)
  const hasIncoming = new Set(cellEdges.map((edge) => edge.to))
  const hasOutgoing = new Set(cellEdges.map((edge) => edge.from))
  const assetBySlug = new Map(assets.map((asset) => [asset.id, asset]))

  const layers = new Map<number, NotebookCellData[]>()
  for (const cell of cells) {
    const level = levels.get(cell.slug) ?? 0
    layers.set(level, [...(layers.get(level) ?? []), cell])
  }

  // Levels run left to right, each as wide as its widest card; the cells of one level stack
  // top to bottom by their own heights, centred on one line.
  const nodes: Node<CellNodeData>[] = []
  let x = 0
  for (const level of [...layers.keys()].sort((left, right) => left - right)) {
    const layer = layers.get(level) ?? []
    const heights = layer.map((cell) => cardSize(cell, sizes).height)
    const total = heights.reduce((sum, height) => sum + height, 0) + GAP_Y * (layer.length - 1)
    let y = -total / 2
    layer.forEach((cell, index) => {
      const asset = assetBySlug.get(cell.slug)
      if (asset) {
        nodes.push({
          id: cell.slug,
          type: 'cell',
          position: { x, y },
          sourcePosition: hasOutgoing.has(cell.slug) ? Position.Right : undefined,
          targetPosition: hasIncoming.has(cell.slug) ? Position.Left : undefined,
          data: { asset, cell },
        })
      }
      y += (heights[index] ?? 0) + GAP_Y
    })
    x += Math.max(...layer.map((cell) => cardSize(cell, sizes).width)) + GAP_X
  }

  // Only the selected cell's lineage shows, as soft curves; "Show all connections" brings the
  // rest back, unlit. Lit edges go last so they paint over the unlit ones they cross.
  const lit = edgesOfCell(cellEdges, selected)
  const edges: Edge[] = cellEdges.map((edge) => {
    const id = edgeId(edge)
    const isLit = lit.has(id)
    return {
      id,
      source: edge.from,
      target: edge.to,
      type: 'default',
      hidden: !isLit && !showAll,
      class: isLit ? 'edge--lit' : undefined,
      markerEnd: isLit ? { type: MarkerType.ArrowClosed, color: 'var(--p-primary-color)' } : MarkerType.ArrowClosed,
    }
  })
  edges.sort((left, right) => Number(lit.has(left.id)) - Number(lit.has(right.id)))

  return { nodes, edges }
}
