import { describe, expect, it } from 'vitest'

import type { CellSummary } from '@/api/slices/workspace/workspace.interface'
import { buildEdges, edgeId, buildCanvasEdges } from '@/components/notebooks/canvas.helpers'
import type { CellEdge } from '@/components/notebooks/notebooks.interface'

const EDGES: CellEdge[] = [
  { from: 'load', to: 'split', input: 'frame' },
  { from: 'split', to: 'train', input: 'train_set' },
  { from: 'split', to: 'evaluate', input: 'test_set' },
  { from: 'train', to: 'report', input: 'model' },
  { from: 'evaluate', to: 'report', input: 'scores' },
]

const ids = (edges: CellEdge[]) => edges.map(edgeId)

describe('connections on the canvas', () => {
  it('starts empty and can show all connections in grey', () => {
    expect(buildCanvasEdges(EDGES, null, false).filter((edge) => !edge.hidden)).toEqual([])
    const all = buildCanvasEdges(EDGES, null, true)
    expect(all).toHaveLength(EDGES.length)
    expect(all.every((edge) => !edge.hidden && !edge.class && edge.type === 'default')).toBe(true)
  })

  it('traces both directions without following siblings or other inputs of descendants', () => {
    const chain = ids([EDGES[0]!, EDGES[1]!, EDGES[3]!])
    for (const showAll of [false, true]) {
      const edges = buildCanvasEdges(EDGES, 'train', showAll)
      const lit = edges.filter((edge) => edge.class === 'edge--lit')
      expect(lit.map((edge) => edge.id)).toEqual(chain)
      expect(lit.every((edge) => !edge.hidden && edge.markerEnd)).toBe(true)
      expect(edges.filter((edge) => !edge.hidden)).toHaveLength(showAll ? 5 : 3)
      expect(edges.slice(-3)).toEqual(lit)
    }
  })

  it('goes beyond the immediate children and stops on cycles', () => {
    const looped = [...EDGES, { from: 'report', to: 'load', input: 'again' }]
    for (const edges of [EDGES, looped]) {
      const visible = buildCanvasEdges(edges, 'load', false).filter((edge) => !edge.hidden)
      expect(visible.map((edge) => edge.id)).toEqual(ids(edges))
    }
  })
})

const cell = (slug: string, consumes: Record<string, string> = {}) =>
  ({ slug, consumes }) as unknown as CellSummary

describe('the edges between cells', () => {
  it('splits a reference at its last dot, as the backend does', () => {
    const cells = [cell('train'), cell('train.v2'), cell('score', { model: 'train.v2.model' })]
    expect(buildEdges(cells)).toEqual([{ from: 'train.v2', to: 'score', input: 'model' }])
  })

  it('draws no edge to a cell that only shares the first part of the name', () => {
    const cells = [cell('train'), cell('score', { model: 'train.v2.model' })]
    expect(buildEdges(cells)).toEqual([])
  })
})
