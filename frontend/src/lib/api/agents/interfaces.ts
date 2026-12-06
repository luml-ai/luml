export const AGENT_CHARACTERS = ['orbie', 'lumen', 'codie', 'glimmer'] as const
export const AGENT_COLORS = ['blue', 'pink', 'gold'] as const

export type AgentCharacter = (typeof AGENT_CHARACTERS)[number]
export type AgentColor = (typeof AGENT_COLORS)[number]
export type AgentStatusValue = 'not_paired' | 'online' | 'offline' | 'retired'

export interface OrganizationAgent {
  id: string
  organization_id: string
  name: string
  character: AgentCharacter
  color: AgentColor
  bucket_secret_id: string | null
  status: AgentStatusValue
  harness: string | null
  created_at: string
}
