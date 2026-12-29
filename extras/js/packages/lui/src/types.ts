export type TableRow = Record<string, unknown>

export interface TableColumn {
  key: string
  label: string
  group?: string
  span?: boolean
  sortable?: boolean
  text?: boolean
  minWidth?: number
  extraWidth?: number
  widthSamples?: readonly string[]
  format?: (value: unknown) => string
}

export interface TableSort {
  key: string
  direction: 'asc' | 'desc'
}

export type Severity = 'primary' | 'secondary' | 'success' | 'info' | 'warn' | 'danger' | 'contrast'

export interface ControlProps {
  size?: 'small' | 'large'
  fluid?: boolean
  disabled?: boolean
  invalid?: boolean
}

export interface Choice {
  label: string
  searchText?: string
  value: string | number
  disabled?: boolean
  group?: string
}
