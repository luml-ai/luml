import { fromCSV, type ColumnTable } from 'arquero'

export const dateOnlyCSVValues = new WeakSet<Date>()
const originalDates = new WeakMap<Date, string>()

// pandas.read_csv defaults. Arquero already treats empty fields as null.
const missingValues = new Set([
  '#N/A',
  '#N/A N/A',
  '#NA',
  '-1.#IND',
  '-1.#QNAN',
  '-NaN',
  '-nan',
  '1.#IND',
  '1.#QNAN',
  '<NA>',
  'N/A',
  'NA',
  'NULL',
  'NaN',
  'None',
  'n/a',
  'nan',
  'null',
])

function inferTypes(source: ColumnTable, text: string): ColumnTable {
  const format: Record<string, (value: string) => string | null> = {}
  for (const column of source.columnNames()) {
    if (source.array(column).some((value) => missingValues.has(value))) {
      format[column] = (value) => (missingValues.has(value) ? null : value)
    }
  }
  return fromCSV(Object.keys(format).length ? source.toCSV({ format }) : text)
}

export function tabularDateReplacer(this: Record<string, unknown>, key: string, value: unknown) {
  // JSON.stringify calls Date.toJSON before the replacer sees the cell.
  const cell = this[key]
  return cell instanceof Date ? (originalDates.get(cell) ?? value) : value
}

export function parseCSV(text: string) {
  const source = fromCSV(text, { autoType: false })
  const table = inferTypes(source, text)
  const exact = new Map<string, unknown[]>()

  for (const column of table.columnNames()) {
    let values: unknown[] | undefined
    for (let row = 0; row < table.numRows(); row++) {
      const value = table.get(column, row)
      const unsafe = typeof value === 'number' && Math.abs(value) > Number.MAX_SAFE_INTEGER
      if (!(value instanceof Date) && !unsafe) continue

      const original = source.get(column, row)
      if (unsafe && /^[+-]?\d+$/.test(original.trim())) {
        values ??= [...table.array(column)]
        values[row] = original.trim()
      } else if (value instanceof Date) {
        originalDates.set(value, original)
        if (/^\d{4}-\d{2}-\d{2}$/.test(original)) dateOnlyCSVValues.add(value)
      }
    }
    if (values) exact.set(column, values)
  }
  return exact.size ? table.assign(Object.fromEntries(exact)) : table
}
