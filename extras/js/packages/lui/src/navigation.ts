export interface BreadcrumbItem {
  label: string
  href?: string
}

export interface StepItem {
  label: string
  disabled?: boolean
}

export interface PageState {
  page: number
  first: number
  rows: number
  pageCount: number
}
