import { ColumnTable, escape } from 'arquero'
import { FilterType, type FilterItem, type IDataTable } from './interfaces'
import { Observable } from '@/utils/observable/Observable'
import { parseCSV, withExactGroupValues } from './csv'

export type SelectTableEvent = { name: string; size: number } | null

export type Events = {
  SELECT_TABLE: SelectTableEvent
}

export class DataTableArquero extends Observable<Events> implements IDataTable {
  private dataTable: ColumnTable | null = null
  private selectedColumns: string[] = []
  private filters: FilterItem[] = []

  private getCurrentData(groups: string[] = []) {
    if (!this.dataTable) throw new Error('You need createTable before')

    let data = withExactGroupValues(this.dataTable, groups)
    if (this.filters.length)
      data = data.filter(
        escape((row: Record<string, unknown>) => this.filteredRow(row, this.filters)),
      )
    if (this.selectedColumns.length) {
      data = data.select([...new Set([...this.selectedColumns, ...groups])])
    }
    return data
  }

  private filteredRow(row: Record<string, unknown>, filters: FilterItem[]) {
    return filters.every((filter) => {
      const columnValue = row[filter.column] as number | string
      const parameter =
        typeof columnValue === 'number' && filter.parameter !== ''
          ? Number(filter.parameter)
          : filter.parameter
      const orderedParameter =
        filter.parameter !== '' && !isNaN(Number(filter.parameter))
          ? Number(filter.parameter)
          : filter.parameter

      switch (filter.filterType) {
        case FilterType.Equals:
          return columnValue === parameter
        case FilterType.NotEquals:
          return columnValue !== parameter
        case FilterType.LessThan:
          return columnValue < orderedParameter
        case FilterType.LessThanOrEqualTo:
          return columnValue <= orderedParameter
        case FilterType.GreaterThan:
          return columnValue > orderedParameter
        case FilterType.GreaterThanOrEqualTo:
          return columnValue >= orderedParameter
        default:
          return true
      }
    })
  }

  async createFormCSV(file: File) {
    this.resetData()
    this.dataTable = parseCSV(await file.text())

    this.emit('SELECT_TABLE', { name: file.name, size: file.size })
  }

  async downloadCSV(fileName: string = 'output.csv') {
    const csvContent = this.getCurrentData().toCSV()

    const blob = new Blob([csvContent], { type: 'text/csv' })
    const url = URL.createObjectURL(blob)
    const a = document.createElement('a')
    a.href = url
    a.download = fileName
    a.style.display = 'none'
    document.body.appendChild(a)
    a.click()

    document.body.removeChild(a)
    URL.revokeObjectURL(url)
  }

  getColumnsCount(): number {
    return this.getCurrentData().numCols()
  }

  getRowsCount(): number {
    return this.getCurrentData().numRows()
  }

  clearTable(): void {
    this.resetData()
    this.emit('SELECT_TABLE', null)
  }

  getColumnNames() {
    return this.getCurrentData().columnNames()
  }

  getObjects() {
    return this.getCurrentData().objects()
  }

  setSelectedColumns(columns: string[]) {
    this.selectedColumns = columns
  }

  getSelectedColumns() {
    return this.selectedColumns
  }

  setFilters(filters: FilterItem[]) {
    this.filters = filters
  }

  getFilters(): FilterItem[] {
    return this.filters
  }

  getDataForTraining(groups: string[] = []) {
    const rows = this.getCurrentData(groups).objects()
    const data = rows.reduce((acc: Record<string, (string | number)[]>, object) => {
      for (const key in object) {
        const value = object[key as keyof typeof object]
        if (acc[key]) {
          acc[key].push(value)
        } else {
          acc[key] = [value]
        }
      }

      return acc
    }, {})
    return data
  }

  resetData() {
    this.dataTable = null
    this.selectedColumns = []
    this.filters = []
  }
}
