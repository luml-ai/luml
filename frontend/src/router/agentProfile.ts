import type { OrganizationAgent } from '@/lib/api/agents/interfaces'

export function agentProfilePath(agent: OrganizationAgent): string {
  return `/organization/${agent.organization_id}/agent/${agent.id}`
}
