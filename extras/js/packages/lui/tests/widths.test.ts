import { describe, expect, it } from 'vitest'
import { columnSize, distributeWidths, readWidths, cellText } from '../src/widths'
import type { TableColumn } from '../src'

const column: TableColumn = { key: 'input.text', label: 'Text' }
const measure = (value: string): number => value.length * 8

describe('column widths', () => {
  it('allows space for a marker alongside formatted text when sizing and fitting', () => {
    const model = { key: 'id', label: 'Model', format: () => 'rag-v3-rerank' }
    const marked = { ...model, extraWidth: 18 }
    for (const fit of [false, true]) {
      const rows = [{ id: 'a' }]
      const plain = columnSize(model, rows, measure, fit)
      expect(columnSize(marked, rows, measure, fit).width).toBe(plain.width + 18)
      expect(columnSize(marked, [], measure, fit)).toEqual(columnSize(model, [], measure, fit))
    }
  })

  it('sizes short values below long inputs, respects headers and caps long values', () => {
    const short = columnSize(column, [{ 'input.text': 'abcde' }], measure)
    const long = columnSize(column, [{ 'input.text': 'x'.repeat(100) }], measure)
    const header = columnSize({ ...column, label: 'A very long header' }, [], measure)
    expect(short.width).toBeLessThan(long.width)
    expect(header.width).toBeGreaterThanOrEqual(measure('A very long header'))
    expect(long.width).toBeLessThan(800)
    expect(
      columnSize(column, [{ 'input.text': 'x'.repeat(100) }], measure, true).width,
    ).toBeGreaterThanOrEqual(800)
    expect(columnSize(column, [], measure).width).toBeGreaterThan(0)
  })

  it('keeps scrolling columns reachable without overwriting a saved first width', () => {
    const sizes = [
      { key: 'id', width: 100, text: false },
      { key: 'text', width: 300, text: true },
    ]
    const saved = new Map([['id', 600]])
    expect(distributeWidths(sizes, saved, 400)[0]).toBeLessThan(400)
    expect(distributeWidths(sizes, saved, 1000)[0]).toBe(600)
  })

  it('shares spare space only among automatic text columns', () => {
    const sizes = [
      { key: 'score', width: 90, text: false },
      { key: 'short', width: 100, text: true },
      { key: 'long', width: 200, text: true },
      { key: 'saved', width: 100, text: true },
    ]
    const saved = new Map([['saved', 110]])
    expect(distributeWidths(sizes, saved, 700)).toEqual([90, 200, 300, 110])
    expect(distributeWidths(sizes, saved, 200)).toEqual([90, 100, 200, 110])
  })

  it('reserves space for scrolling after all pinned widths, including saved sizes', () => {
    const sizes = ['id', 'model', 'score'].map((key) => ({ key, width: 100, text: false }))
    const saved = new Map([
      ['id', 600],
      ['model', 500],
    ])
    const [id, model] = distributeWidths(sizes, saved, 400, 2)
    expect(id).toBeGreaterThanOrEqual(64)
    expect(model).toBeGreaterThanOrEqual(64)
    expect(id + model).toBeLessThanOrEqual(400 - 64)
    expect(distributeWidths(sizes, saved, 1200, 2)).toEqual([600, 500, 100])
    expect(distributeWidths(sizes, saved, 400, 0)).toEqual([600, 500, 100])
  })

  it('ignores corrupt persisted sizes', () => {
    expect(readWidths('bad json').size).toBe(0)
    expect(readWidths('null').size).toBe(0)
    expect(readWidths('{"x":-1,"y":"200","valid":120,"z":1e300}')).toEqual(
      new Map([['valid', 120]]),
    )
  })

  it('uses the same full text for formatted, structured and empty values', () => {
    expect(cellText(column, { ok: false })).toBe('{"ok":false}')
    expect(cellText(column, null)).toBe('')
    expect(cellText({ ...column, format: String }, 0)).toBe('0')
  })
})
