import { expect, it } from 'vitest'
import { column, distributionStats, sampleDistributions } from '../distributions'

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
  expect(stats.outside).toBeCloseTo(4 / (1998 * 4 + 4), 8)
  const { shown, every } = sampleDistributions(runs, stats.main, 100)
  expect(every).toBe(20)
  expect(shown[0]!.marks).toEqual([8, 9])
  expect(shown[0]!.columns.filter((c) => c.above || c.below).map((c) => c.step)).toEqual([100])
  const zoomed = sampleDistributions(runs, stats.main, 100, [35, 65])
  expect(zoomed.every).toBe(1)
  expect(zoomed.shown[0]!.columns.map((c) => c.step)).toEqual([35, 40, 45, 50, 55, 60, 65])
  expect(
    sampleDistributions(runs, stats.full, 100).shown[0]!.columns.some((c) => c.above || c.below),
  ).toBe(false)
})

it('preserves finite shares per step with varying ranges, constant values and empty steps', () => {
  const empty = { ...point, min: null, max: null, counts: [0], nan_count: 2 }
  const constant = { ...point, min: 1e-6, max: 1e-6, counts: [15] }
  const stats = distributionStats([{ ...run, points: [constant, empty] }])
  expect(stats.full[0]).toBeLessThan(1e-6)
  expect(stats.full[1]).toBeGreaterThan(1e-6)
  expect(column(empty, stats.full).shares.every((v) => v === 0)).toBe(true)
  expect(column(constant, stats.full).shares.filter(Boolean)).toEqual([1])
  expect(column({ ...point, nan_count: 20, inf_count: 2 }, [-1, 1]).shares.filter(Boolean)).toEqual(
    [0.25, 0.75],
  )
  expect(column(point, [0, 1])).toMatchObject({ above: false, below: true })
  expect(distributionStats([{ ...run, points: [empty] }])).toMatchObject({
    outside: 0,
    invalid: [0],
  })
})
