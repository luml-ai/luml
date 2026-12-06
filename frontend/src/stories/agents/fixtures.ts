import type { Decorator } from '@storybook/vue3'
import type { AgentCharacter, AgentColor, OrganizationAgent } from '@/lib/api/agents/interfaces'

export const withAgentStoryPadding: Decorator = (story) => ({
  components: { story },
  template: '<div style="padding: 16px"><story /></div>',
})

function agent(
  id: string,
  name: string,
  character: AgentCharacter,
  color: AgentColor,
  harness: string | null,
  day: number,
  status: OrganizationAgent['status'] = 'online',
): OrganizationAgent {
  const created = `2026-11-${String(day).padStart(2, '0')}T12:00:00Z`
  return {
    id,
    organization_id: 'acme',
    name,
    character,
    color,
    bucket_secret_id: 'acme-ml-store',
    harness,
    status,
    llm: null,
    client_version: harness ? '0.2.0' : null,
    capabilities: {},
    paired_at: harness ? created : null,
    created_at: created,
  }
}

export const orbie = agent('a1', 'Orbie', 'orbie', 'blue', 'Claude Code', 2)
export const lumen = agent('a2', 'Lumen', 'lumen', 'pink', 'Codex', 4, 'offline')
export const codie = agent('a3', 'Codie', 'codie', 'gold', 'opencode', 6)
export const notPairedAgent = agent('a4', 'Shiny 01', 'lumen', 'gold', null, 9, 'not_paired')

export const manyAgents: OrganizationAgent[] = [
  orbie,
  codie,
  agent('a5', 'Glimmer', 'glimmer', 'blue', 'Claude Code', 10),
  agent('a6', 'Pixel', 'codie', 'pink', 'Codex', 11),
  agent('a7', 'Nova', 'lumen', 'blue', 'Claude Code', 12),
  agent('a8', 'Sol', 'orbie', 'gold', 'opencode', 13),
  agent('a9', 'Iris', 'glimmer', 'pink', 'Codex', 14),
]

export function profileLink(agent: OrganizationAgent): string {
  return `/organization/${agent.organization_id}/agent/${agent.id}`
}
