import type { WorkspaceSort } from '@/api/slices/workspace/workspace.interface'

export const FLOW_FILE_EXTENSION = '.flow'

export const WORKSPACE_SORT_OPTIONS: { label: string; value: WorkspaceSort }[] = [
  { label: 'Default order', value: 'default' },
  { label: 'Name, ascending', value: 'name' },
  { label: 'Name, descending', value: '-name' },
  { label: 'Size, ascending', value: 'size' },
  { label: 'Size, descending', value: '-size' },
  { label: 'Last modified, ascending', value: 'modified' },
  { label: 'Last modified, descending', value: '-modified' },
  { label: 'Type, ascending', value: 'type' },
  { label: 'Type, descending', value: '-type' },
]
