import type { TableColumn, TableRow } from './types'

const minWidth = 64
const maxWidth = 2000

interface ColumnSize {
  key: string
  width: number
  text: boolean
}

export function cellText(column: TableColumn, value: unknown): string {
  if (column.format) return column.format(value)
  if (value == null) return ''
  return typeof value === 'object' ? JSON.stringify(value) : String(value)
}

export function columnSize(
  column: TableColumn,
  rows: TableRow[],
  measure: (text: string, header?: boolean) => number,
  fit = false,
): ColumnSize {
  const limit = fit ? maxWidth : 420
  const padding = 24 + (column.extraWidth ?? 0)
  let width = measure(column.label, true) + (column.sortable ? 48 : 28)
  for (const sample of column.widthSamples ?? []) {
    width = Math.max(width, measure(sample) + padding)
  }
  let text = false
  for (const row of rows) {
    const value = row[column.key]
    text ||= typeof value === 'string'
    if (width >= limit && (text || fit || column.text !== undefined)) break
    const content = measure(cellText(column, value).slice(0, 512))
    width = Math.max(width, content + padding)
  }
  return {
    key: column.key,
    width: Math.min(limit, Math.max(minWidth, column.minWidth ?? 0, Math.ceil(width))),
    text: column.text ?? text,
  }
}

export function distributeWidths(
  sizes: ColumnSize[],
  saved: Map<string, number>,
  available: number,
  pinnedCount = 1,
): number[] {
  const widths = sizes.map(({ key, width }) => saved.get(key) ?? width)
  // Reserve room for each pin and at least one scrolling column, even after a resize.
  const pins = Math.min(pinnedCount, widths.length)
  let budget = Math.max(0, available - minWidth * Math.min(pins + 1, widths.length))
  for (let index = 0; available > 0 && index < pins; index++) {
    widths[index] = Math.min(widths[index], minWidth + budget)
    budget -= widths[index] - minWidth
  }
  let spare = available - widths.reduce((total, width) => total + width, 0)
  const flexible = sizes.map(({ key, text }) => text && !saved.has(key))
  let remaining = flexible.filter(Boolean).length
  for (let index = 0; spare > 0 && index < widths.length; index++) {
    if (!flexible[index]) continue
    const extra = Math.ceil(spare / remaining)
    remaining--
    widths[index] += extra
    spare -= extra
  }
  return widths
}

export function readWidths(raw: string | null): Map<string, number> {
  const saved = new Map<string, number>()
  if (!raw) return saved
  try {
    const data: unknown = JSON.parse(raw)
    if (!data || typeof data !== 'object' || Array.isArray(data)) return saved
    for (const [key, width] of Object.entries(data)) {
      if (typeof width === 'number' && resizeWidth(width) === width) {
        saved.set(key, width)
      }
    }
  } catch {
    // Invalid storage should not prevent the table from rendering.
  }
  return saved
}

export function resizeWidth(width: number): number {
  return Math.min(maxWidth, Math.max(minWidth, Math.round(width)))
}
