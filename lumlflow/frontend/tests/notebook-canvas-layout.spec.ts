import { describe, expect, it } from 'vitest'

import type { CellSummary } from '@/api/slices/workspace/workspace.interface'
import { buildEdges, layoutCells } from '@/components/notebooks/canvas.helpers'

const cell = (slug: string, consumes: Record<string, string> = {}) =>
  ({ slug, consumes }) as unknown as CellSummary

const cells = [
  cell('load'),
  cell('train', { frame: 'load.frame' }),
  cell('evaluate', { frame: 'load.frame' }),
  cell('report', { model: 'train.model' }),
]
const sizes = new Map([
  ['load', { width: 880, height: 480 }],
  ['train', { width: 640, height: 428 }],
  ['evaluate', { width: 960, height: 620 }],
  ['report', { width: 640, height: 500 }],
])

describe('the canvas layout', () => {
  it('centres each column and leaves 120px after its widest card, even out of order', () => {
    const unordered = [cells[3]!, ...cells.slice(0, 3)]
    const positions = layoutCells(unordered, buildEdges(unordered), {}, sizes)
    expect(Object.fromEntries(positions)).toEqual({
      load: { x: 0, y: -240 },
      train: { x: 1000, y: -548 },
      evaluate: { x: 1000, y: -72 },
      report: { x: 2080, y: -250 },
    })
  })

  it('reflows growing and new cards with 48px gaps and leaves only dragged cards fixed', () => {
    const pinned = { train: { x: -450, y: 120 }, gone: { x: 0, y: 0 } }
    const before = layoutCells(cells, buildEdges(cells), pinned, sizes)
    const grown = [...cells, cell('score', { frame: 'load.frame' })]
    const measured = new Map(sizes).set('score', { width: 1200, height: 1000 })
    const after = layoutCells(grown, buildEdges(grown), pinned, measured)
    expect(after.has('gone')).toBe(false)
    expect(after.get('train')).toEqual(pinned.train)
    expect(after.get('evaluate')).not.toEqual(before.get('evaluate'))
    expect(after.get('score')!.y - after.get('evaluate')!.y).toBe(620 + 48)
    expect(after.get('report')!.x).toBe(2320)
    measured.set('evaluate', { width: 1500, height: 1250 })
    const resized = layoutCells(grown, buildEdges(grown), pinned, measured)
    expect(resized.get('train')).toEqual(pinned.train)
    expect(resized.get('score')!.y - resized.get('evaluate')!.y).toBe(1250 + 48)
    expect(resized.get('report')!.x).toBe(2620)
  })
})
