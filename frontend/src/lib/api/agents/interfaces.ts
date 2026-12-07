export const AGENT_CHARACTERS = ['orbie', 'lumen', 'codie', 'glimmer'] as const
export const AGENT_COLORS = ['blue', 'pink', 'gold'] as const

export type AgentCharacter = (typeof AGENT_CHARACTERS)[number]
export type AgentColor = (typeof AGENT_COLORS)[number]
export type AgentStatusValue = 'not_paired' | 'online' | 'offline' | 'retired'

export interface AgentOrbit {
  id: string
  name: string
  added_at: string
}

export interface OrganizationAgent {
  id: string
  organization_id: string
  name: string
  character: AgentCharacter
  color: AgentColor
  bucket_secret_id: string | null
  status: AgentStatusValue
  harness: string | null
  llm: string | null
  client_version: string | null
  client_update: {
    status: 'available' | 'updating' | 'failed'
    version: string
    reason: string | null
  } | null
  capabilities: Record<string, { version: number; [field: string]: unknown }>
  paired_at: string | null
  last_seen_at: string | null
  created_at: string
}

export type BackupSchedule = 'daily' | 'weekly'

export interface MemoryCheckpoint {
  id: string
  harness: string
  possibly_incompatible: boolean
  taken_at: string
  size: number
}

export interface AgentMemory {
  bucket: string | null
  schedule: BackupSchedule | null
  checkpoints: MemoryCheckpoint[]
  error: 'backup_failed' | 'bucket_unavailable' | 'restore_failed' | null
  pending: boolean
}
