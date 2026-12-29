import type { TagSeverity } from '@/types/tag'

const STATUS_SEVERITY: Record<string, TagSeverity> = {
  active: 'success',
  running: 'success',
  pending: 'warn',
  deletion_pending: 'warn',
  failed: 'danger',
  error: 'danger',
  deletion_failed: 'danger',
  not_responding: 'danger',
}

export function getDeploymentStatusSeverity(status: string): TagSeverity {
  return STATUS_SEVERITY[status.toLowerCase()] ?? 'secondary'
}

export function getDeploymentStatusLabel(status: string): string {
  return status.replace(/_/g, ' ')
}
