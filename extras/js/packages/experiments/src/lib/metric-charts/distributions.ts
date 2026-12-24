import type { DistributionPoint } from '@/metric-buckets/types'
import type { ModelInfo } from '@/interfaces/interfaces'

export type DistributionRun = ModelInfo & { points: DistributionPoint[] }
type Range = [number, number]

// Each step has its own bin edges. Only the bin counts and extrema survive logging.
function center(point: DistributionPoint, index: number) {
  const fraction = (index + 0.5) / point.counts.length
  return point.min! * (1 - fraction) + point.max! * fraction
}

export function distributionStats(runs: DistributionRun[]) {
  const invalid = new Set<number>()
  let min = Infinity
  let max = -Infinity
  let total = 0
  let mean = 0
  let varianceSum = 0
  for (const { points } of runs) {
    for (const point of points) {
      if (point.nan_count || point.inf_count) invalid.add(point.step)
      if (point.min === null || point.max === null) continue
      min = Math.min(min, point.min)
      max = Math.max(max, point.max)
      point.counts.forEach((count, i) => {
        if (!count) return
        // Weighted online variance avoids expanding counts into individual values.
        const delta = center(point, i) - mean
        total += count
        mean += delta * (count / total)
        varianceSum += count * delta * (center(point, i) - mean)
      })
    }
  }
  if (!total) min = max = 0
  const spread = total ? 4 * Math.sqrt(varianceSum / total) : 0
  const cut: Range = [Math.max(min, mean - spread), Math.min(max, mean + spread)]
  let outside = 0
  if (cut[0] < cut[1] && (min < cut[0] || max > cut[1])) {
    for (const { points } of runs) {
      for (const point of points) {
        point.counts.forEach((count, i) => {
          if (!count) return
          const value = center(point, i)
          if (value < cut[0] || value > cut[1]) outside += count
        })
      }
    }
  }
  const pad = min === max ? Math.abs(min) * 0.05 || 0.5 : 0
  const full: Range = [
    Math.max(-Number.MAX_VALUE, min - pad),
    Math.min(Number.MAX_VALUE, max + pad),
  ]
  return {
    full,
    main: outside ? cut : full,
    outside: outside / (total || 1),
    invalid: [...invalid].sort((a, b) => a - b),
  }
}

// Put different ranges on one value axis without combining samples from different steps.
export const ROWS = 64
export function column(point: DistributionPoint, [low, high]: Range) {
  const shares = Array<number>(ROWS).fill(0)
  const total = point.counts.reduce((sum, n) => sum + n, 0)
  let above = false
  let below = false
  point.counts.forEach((count, i) => {
    if (!count) return
    const value = center(point, i)
    if (value < low) below = true
    else if (value > high) above = true
    else {
      const fraction = Number.isFinite(high - low)
        ? (value - low) / (high - low)
        : (value / 2 - low / 2) / (high / 2 - low / 2)
      const row = Math.min(ROWS - 1, Math.floor(fraction * ROWS))
      shares[row] = shares[row]! + count / total
    }
  })
  return { shares, above, below }
}

export function sampleDistributions(
  runs: DistributionRun[],
  range: Range,
  width: number,
  zoom?: Range,
) {
  const capacity = Math.max(1, Math.floor(width / runs.length))
  let peak = 0
  let every = 1
  const shown = runs.map((run) => {
    const points = zoom
      ? run.points.filter((p) => p.step >= zoom[0] && p.step <= zoom[1])
      : run.points
    const stride = Math.max(1, Math.ceil(points.length / capacity))
    every = Math.max(every, stride)
    const columns = []
    const marks: number[] = []
    for (const [index, point] of points.entries()) {
      if (point.nan_count || point.inf_count) marks.push(index)
      if (index % stride) continue
      const bin = column(point, range)
      peak = Math.max(peak, ...bin.shares)
      columns.push({ ...bin, step: point.step, index })
    }
    return { ...run, points, stride, columns, marks }
  })
  return { shown, peak, every }
}
