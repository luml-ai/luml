import type { DistributionPoint } from '@/metric-buckets/types'
import type { ModelInfo } from '@/interfaces/interfaces'

export type DistributionRun = ModelInfo & { points: DistributionPoint[] }
type Range = [number, number]
export type Grid = { range: Range; rows: number; widened: number }

// Each step has its own bin edges. Only the bin counts and extrema survive logging.
function center(point: DistributionPoint, index: number) {
  const fraction = (index + 0.5) / point.counts.length
  return point.min! * (1 - fraction) + point.max! * fraction
}

// Measured in rows from the bottom of the range. Halving keeps extreme spans finite.
export function rowPosition(value: number, { range: [low, high], rows }: Omit<Grid, 'widened'>) {
  const fraction =
    Number.isFinite(high - low) && Number.isFinite(value - low)
      ? (value - low) / (high - low)
      : (value / 2 - low / 2) / (high / 2 - low / 2)
  return fraction * rows
}

// Where inside a stored bin its values lie is unknown, so they count as evenly spread.
export function column(point: DistributionPoint, grid: Omit<Grid, 'widened'>) {
  const { range, rows } = grid
  const shares = Array<number>(rows).fill(0)
  const total = point.counts.reduce((sum, n) => sum + n, 0)
  let above = 0
  let below = 0
  if (!total || point.min === null || point.max === null) return { shares, above, below }
  const start = rowPosition(point.min, grid)
  const size = (rowPosition(point.max, grid) - start) / point.counts.length
  point.counts.forEach((count, i) => {
    if (!count) return
    const share = count / total
    const from = start + size * i
    const to = start + size * (i + 1)
    if (!(to > from)) {
      if (from < 0) below += share
      else if (from > rows) above += share
      else {
        const row = Math.min(rows - 1, Math.floor(from))
        shares[row] = shares[row]! + share
      }
      return
    }
    const density = share / (to - from)
    below += density * Math.max(0, Math.min(to, 0) - from)
    above += density * Math.max(0, to - Math.max(from, rows))
    const end = Math.min(to, rows)
    for (let row = Math.floor(Math.max(from, 0)); row < end; row++)
      shares[row] = shares[row]! + density * (Math.min(end, row + 1) - Math.max(from, row))
  })
  // The extrema are exact, unlike positions, which can round past the edge.
  return {
    shares,
    above: point.max > range[1] ? above : 0,
    below: point.min < range[0] ? below : 0,
  }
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
        const { above, below } = column(point, { range: cut, rows: 1 })
        outside += (above + below) * point.counts.reduce((sum, n) => sum + n, 0)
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

export const ROWS = 64
export const MAX_ROWS = 512

// The full range continues the bins of the main one, so both show the same bin width.
// Past `limit` rows, every `widened` neighbouring bins become one.
export function distributionGrid(
  { main, full }: { main: Range; full: Range },
  showFull: boolean,
  limit = MAX_ROWS,
): Grid {
  if (!showFull || (main[0] === full[0] && main[1] === full[1]))
    return { range: main, rows: ROWS, widened: 1 }
  const grid = { range: main, rows: ROWS }
  const below = Math.max(0, Math.ceil(-rowPosition(full[0], grid)))
  const above = Math.max(ROWS, Math.ceil(rowPosition(full[1], grid)))
  const max = Math.max(ROWS, limit)
  let widened = Math.ceil((below + above) / max)
  const down = () => Math.ceil(below / widened)
  const up = () => Math.ceil(above / widened)
  while (down() + up() > max) widened++
  const edge = (row: number) => main[0] * (1 - row / ROWS) + main[1] * (row / ROWS)
  return {
    range: [
      Math.max(-Number.MAX_VALUE, Math.min(full[0], edge(-down() * widened))),
      Math.min(Number.MAX_VALUE, Math.max(full[1], edge(up() * widened))),
    ],
    rows: down() + up(),
    widened,
  }
}

export function sampleDistributions(
  runs: DistributionRun[],
  grid: Grid,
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
      const bin = column(point, grid)
      peak = Math.max(peak, ...bin.shares)
      columns.push({ ...bin, step: point.step, index })
    }
    return { ...run, points, stride, columns, marks }
  })
  return { shown, peak, every }
}
