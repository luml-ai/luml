import type { WorkspaceSortKey } from '@/api/slices/workspace/workspace.interface'

export const FLOW_FILE_EXTENSION = '.flow'

export const WORKSPACE_SORT_OPTIONS: { label: string; value: WorkspaceSortKey | 'default' }[] = [
  { label: 'Default order', value: 'default' },
  { label: 'Name', value: 'name' },
  { label: 'Size', value: 'size' },
  { label: 'Last modified', value: 'modified' },
  { label: 'Type', value: 'type' },
]
