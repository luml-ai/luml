export type TableRow = Record<string, unknown>

export interface TableColumn {
  key: string
  label: string
  group?: string
  span?: boolean
  sortable?: boolean
  text?: boolean
  format?: (value: unknown) => string
}

export interface TableSort {
  key: string
  direction: 'asc' | 'desc'
}
