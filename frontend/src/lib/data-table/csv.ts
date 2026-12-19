import { fromCSV, type ColumnTable } from 'arquero'

export const dateOnlyCSVValues = new WeakSet<Date>()
const exactIntegerColumns = new WeakMap<ColumnTable, Map<string, unknown[]>>()

export function withExactGroupValues(table: ColumnTable, groups: string[]): ColumnTable {
  const columns = exactIntegerColumns.get(table)
  if (!columns || !groups.length) return table
  const selected = [...columns].filter(([name]) => groups.includes(name))
  return selected.length ? table.assign(Object.fromEntries(selected)) : table
}

export function tabularDateReplacer(this: Record<string, unknown>, key: string, value: unknown) {
  // JSON.stringify calls Date.toJSON before the replacer sees the cell.
  const cell = this[key]
  return cell instanceof Date && dateOnlyCSVValues.has(cell)
    ? cell.toISOString().slice(0, 10)
    : value
}

export function parseCSV(text: string) {
  const table = fromCSV(text)
  const exact = new Map<string, unknown[]>()
  let source: ColumnTable | undefined

  for (const column of table.columnNames()) {
    let values: unknown[] | undefined
    for (let row = 0; row < table.numRows(); row++) {
      const value = table.get(column, row)
      const unsafe = typeof value === 'number' && Math.abs(value) > Number.MAX_SAFE_INTEGER
      if (!(value instanceof Date) && !unsafe) continue

      source ??= fromCSV(text, { autoType: false })
      const original = source.get(column, row)
      if (unsafe && /^[+-]?\d+$/.test(original)) {
        // Groups are chosen after upload. Keep ordinary features in their inferred types.
        values ??= [...table.array(column)]
        values[row] = original
      } else if (value instanceof Date && /^\d{4}-\d{2}-\d{2}$/.test(original)) {
        // Retain date-only provenance without changing timestamps used for export.
        dateOnlyCSVValues.add(value)
      }
    }
    if (values) exact.set(column, values)
  }
  if (exact.size) exactIntegerColumns.set(table, exact)
  return table
}
