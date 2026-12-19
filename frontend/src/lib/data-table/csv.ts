import { fromCSV, type ColumnTable } from 'arquero'

export const dateOnlyCSVValues = new WeakSet<Date>()

export function tabularDateReplacer(this: Record<string, unknown>, key: string, value: unknown) {
  // JSON.stringify calls Date.toJSON before the replacer sees the cell.
  const cell = this[key]
  return cell instanceof Date && dateOnlyCSVValues.has(cell)
    ? cell.toISOString().slice(0, 10)
    : value
}

export function parseCSV(text: string) {
  const table = fromCSV(text)
  let source: ColumnTable | undefined

  for (const column of table.columnNames()) {
    for (let row = 0; row < table.numRows(); row++) {
      const value = table.get(column, row)
      if (!(value instanceof Date)) continue

      // Retain date-only provenance without changing timestamps used for export.
      source ??= fromCSV(text, { autoType: false })
      if (/^\d{4}-\d{2}-\d{2}$/.test(source.get(column, row))) {
        dateOnlyCSVValues.add(value)
      }
    }
  }
  return table
}
