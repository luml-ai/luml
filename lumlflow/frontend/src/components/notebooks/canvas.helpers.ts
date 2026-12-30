import { MarkerType, type Edge } from '@vue-flow/core'
import type { CellSummary } from '@/api/slices/workspace/workspace.interface'
import type {
  CanvasLayoutSize,
  CanvasPosition,
  CellEdge,
} from '@/components/notebooks/notebooks.interface'

function producerOf(reference: string): string {
  const dot = reference.lastIndexOf('.')
  return dot === -1 ? reference : reference.slice(0, dot)
}

export function buildEdges(cells: CellSummary[]): CellEdge[] {
  const slugs = new Set(cells.map((cell) => cell.slug))
  const edges: CellEdge[] = []
  for (const cell of cells) {
    for (const [input, reference] of Object.entries(cell.consumes)) {
      const from = producerOf(reference)
      if (slugs.has(from) && from !== cell.slug) edges.push({ from, to: cell.slug, input })
    }
  }
  return edges
}

export function buildCanvasEdges(
  edges: CellEdge[],
  selected: string | null,
  showAll: boolean,
): Edge[] {
  const lit = new Set<string>()
  // Trace the two directions separately. Turning around at a descendant would
  // include its other inputs, which are outside the selected cell's chain.
  if (selected) {
    for (const direction of ['from', 'to'] as const) {
      const adjacent = new Map<string, CellEdge[]>()
      for (const edge of edges) {
        const bucket = adjacent.get(edge[direction]) ?? []
        bucket.push(edge)
        adjacent.set(edge[direction], bucket)
      }
      const visited = new Set<string>()
      const pending = [selected]
      while (pending.length) {
        const current = pending.pop()!
        if (visited.has(current)) continue
        visited.add(current)
        for (const edge of adjacent.get(current) ?? []) {
          lit.add(edgeId(edge))
          pending.push(direction === 'from' ? edge.to : edge.from)
        }
      }
    }
  }

  const connections: Edge[] = edges.map((edge) => {
    const id = edgeId(edge)
    const active = lit.has(id)
    return {
      id,
      source: edge.from,
      target: edge.to,
      type: 'default',
      hidden: !active && !showAll,
      class: active ? 'edge--lit' : undefined,
      markerEnd: active
        ? { type: MarkerType.ArrowClosed, color: 'var(--p-primary-color)' }
        : MarkerType.ArrowClosed,
    }
  })
  // SVG paints in order. Keep highlighted connections above the grey ones.
  return connections.sort((a, b) => Number(lit.has(a.id)) - Number(lit.has(b.id)))
}

export function edgeId(edge: CellEdge): string {
  return `e-${edge.from}-${edge.to}-${edge.input}`
}

function buildLevels(cells: CellSummary[], edges: CellEdge[]): Map<string, number> {
  const parents = new Map<string, string[]>(cells.map((cell) => [cell.slug, []]))
  for (const edge of edges) parents.get(edge.to)?.push(edge.from)

  const levels = new Map<string, number>()
  function levelOf(slug: string, guard: Set<string>): number {
    if (levels.has(slug)) return levels.get(slug) as number
    if (guard.has(slug)) return 0
    guard.add(slug)
    const cellParents = parents.get(slug) ?? []
    const level =
      cellParents.length === 0
        ? 0
        : 1 + Math.max(...cellParents.map((parent) => levelOf(parent, guard)))
    levels.set(slug, level)
    return level
  }
  for (const cell of cells) levelOf(cell.slug, new Set())
  return levels
}

const wideKinds = new Set(['frame', 'dataset', 'eval', 'plot', 'metric', 'experiment'])

export function cardWidth(cell: CellSummary, widePreview = false): number {
  return widePreview || Object.values(cell.kinds ?? {}).some((kind) => wideKinds.has(kind))
    ? 880
    : 640
}

export function layoutCells(
  cells: CellSummary[],
  edges: CellEdge[],
  stored: Record<string, CanvasPosition>,
  sizes: Map<string, CanvasLayoutSize>,
): Map<string, CanvasPosition> {
  const levels = buildLevels(cells, edges)
  const columns = new Map<number, CellSummary[]>()
  for (const cell of cells) {
    const level = levels.get(cell.slug) ?? 0
    const column = columns.get(level) ?? []
    column.push(cell)
    columns.set(level, column)
  }

  const positions = new Map<string, CanvasPosition>()
  let x = 0
  for (const [, column] of [...columns].sort(([a], [b]) => a - b)) {
    const cards = column.map(
      (cell) => sizes.get(cell.slug) ?? { width: cardWidth(cell), height: 428 },
    )
    const height = cards.reduce((sum, card) => sum + card.height, 0) + 48 * (column.length - 1)
    let y = -height / 2
    column.forEach(({ slug }, index) => {
      // Keep the slot so dragging one card doesn't move its neighbours under it.
      positions.set(
        slug,
        Object.prototype.hasOwnProperty.call(stored, slug) ? { ...stored[slug]! } : { x, y },
      )
      y += cards[index]!.height + 48
    })
    x += Math.max(...cards.map((card) => card.width)) + 120
  }
  return positions
}
