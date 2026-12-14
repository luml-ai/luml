import type { TableSortOrder } from '@/constants/traces'

export interface TableColumn<Field extends string> {
  label: string
  width: number
  field?: Field
  numeric?: boolean
}

export interface TableSort<Field extends string> {
  field: Field
  order: TableSortOrder
}
