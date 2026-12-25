import { expect, it } from 'vitest'
import {
  column,
  distributionGrid,
  distributionStats,
  MAX_ROWS,
  ROWS,
  sampleDistributions,
} from '../distributions'

const point = {
  step: 0,
  min: -1,
  max: 1,
  counts: [1, 3],
  nan_count: 0,
  inf_count: 0,
  logged_ms: null,
}
const run = { name: 'run', color: 'red', points: [point] }

it('keeps unsampled nonfinite marks and counts every outlier but only flags displayed columns', () => {
  const points = Array.from({ length: 2000 }, (_, i) => ({ ...point, step: i * 5 }))
  points[8]!.nan_count = 1
  points[9]!.inf_count = 2
  for (const index of [12, 20])
    points[index] = { ...points[index]!, min: -500, max: 500, counts: [1, 1] }
  const runs = [{ ...run, points }]
  const stats = distributionStats(runs)
  expect(stats.invalid).toEqual([40, 45])
  expect(stats.main[0]).toBeGreaterThan(-500)
  // Values spread evenly over -500..500, minus the part of that spread inside the main range.
  const inside = (stats.main[1] - stats.main[0]) / 1000
  expect(stats.outside).toBeCloseTo((4 * (1 - inside)) / (1998 * 4 + 4), 8)
  const main = distributionGrid(stats, false)
  const full = distributionGrid(stats, true)
  const { shown, every } = sampleDistributions(runs, main, 100)
  expect(every).toBe(20)
  expect(shown[0]!.marks).toEqual([8, 9])
  expect(shown[0]!.columns.filter((c) => c.above || c.below).map((c) => c.step)).toEqual([100])
  const zoomed = sampleDistributions(runs, main, 100, [35, 65])
  expect(zoomed.every).toBe(1)
  expect(zoomed.shown[0]!.columns.map((c) => c.step)).toEqual([35, 40, 45, 50, 55, 60, 65])
  expect(
    sampleDistributions(runs, full, 100).shown[0]!.columns.some((c) => c.above || c.below),
  ).toBe(false)
})

it('preserves finite shares per step with varying ranges, constant values and empty steps', () => {
  const empty = { ...point, min: null, max: null, counts: [0], nan_count: 2 }
  const constant = { ...point, min: 1e-6, max: 1e-6, counts: [15] }
  const stats = distributionStats([{ ...run, points: [constant, empty] }])
  expect(stats.full[0]).toBeLessThan(1e-6)
  expect(stats.full[1]).toBeGreaterThan(1e-6)
  const grid = distributionGrid(stats, true)
  expect(column(empty, grid).shares.every((v) => v === 0)).toBe(true)
  expect(column(constant, grid).shares.filter(Boolean)).toEqual([1])
  expect(
    column({ ...point, nan_count: 20, inf_count: 2 }, { range: [-1, 1], rows: 2 }).shares,
  ).toEqual([0.25, 0.75])
  expect(column(point, { range: [0, 1], rows: 64 })).toMatchObject({ above: 0, below: 0.25 })
  expect(distributionStats([{ ...run, points: [empty] }])).toMatchObject({
    outside: 0,
    invalid: [0],
  })
})

const sum = (values: number[]) => values.reduce((a, b) => a + b, 0)
const wide = { ...point, step: 0, min: -3, max: 5, counts: Array<number>(64).fill(1) }
const narrow = { ...point, step: 1, min: -0.5, max: 0.5, counts: Array<number>(64).fill(100) }

it('extends the main bins over the full range without moving them or losing values', () => {
  const stats = { main: [-1, 1] as [number, number], full: [-3, 5] as [number, number] }
  const main = distributionGrid(stats, false)
  const full = distributionGrid(stats, true)
  expect(main).toEqual({ range: [-1, 1], rows: ROWS, widened: 1 })
  expect(full).toEqual({ range: [-3, 5], rows: ROWS * 4, widened: 1 })
  // An uneven range still gets whole bins of the same width, up to one more at each end.
  const uneven = distributionGrid({ ...stats, full: [-1.01, 1.7] }, true)
  expect(uneven.rows).toBe(1 + 64 + 23)
  expect((uneven.range[1] - uneven.range[0]) / uneven.rows).toBeCloseTo(2 / 64, 12)
  for (const p of [wide, narrow]) {
    const cut = column(p, main)
    const all = column(p, full)
    expect(sum(cut.shares) + cut.above + cut.below).toBeCloseTo(1, 12)
    expect(sum(all.shares)).toBeCloseTo(1, 12)
    all.shares.slice(64, 128).forEach((v, i) => expect(v).toBeCloseTo(cut.shares[i]!, 12))
  }
  expect(column(wide, main)).toMatchObject({ above: 0.5, below: 0.25 })
})

it('merges a whole number of bins once the full range needs too many rows', () => {
  const main: [number, number] = [-1, 1]
  const grid = distributionGrid({ main, full: [-10, 90] }, true)
  expect(grid.widened).toBe(7)
  expect(grid.rows).toBeLessThanOrEqual(MAX_ROWS)
  expect((grid.range[1] - grid.range[0]) / grid.rows).toBeCloseTo((7 * 2) / 64, 10)
  expect(grid.range[0]).toBeLessThanOrEqual(-10)
  expect(grid.range[1]).toBeGreaterThanOrEqual(90)
  expect(sum(column({ ...wide, min: -10, max: 90 }, grid).shares)).toBeCloseTo(1, 12)
  expect(distributionGrid({ main, full: [-2, 2] }, true, 100)).toMatchObject({
    rows: 64,
    widened: 2,
  })
})

it('spreads a wide stored bin over the rows it covers instead of leaving stripes', () => {
  const { shares } = column(wide, distributionGrid({ main: [-1, 1], full: [-3, 5] }, true))
  shares.forEach((v) => expect(v).toBeCloseTo(1 / 256, 12))
})

it('keeps extreme and adjacent floats drawable', () => {
  const huge = { ...point, min: -Number.MAX_VALUE, max: Number.MAX_VALUE }
  const close = { ...point, min: 1, max: 1 + Number.EPSILON }
  for (const p of [huge, close]) {
    const stats = distributionStats([{ ...run, points: [p] }])
    for (const showFull of [false, true]) {
      const { shares, above, below } = column(p, distributionGrid(stats, showFull))
      expect(sum(shares) + above + below).toBeCloseTo(1, 12)
    }
  }
  const { range } = distributionGrid({ main: [-1e307, 1e307], full: [-1.7e308, 1.7e308] }, true)
  expect(range.every(Number.isFinite)).toBe(true)
})
