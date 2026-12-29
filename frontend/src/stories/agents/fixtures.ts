import type { Decorator } from '@storybook/vue3'
import type {
  AgentCharacter,
  AgentColor,
  AgentPermission,
  OrganizationAgent,
} from '@/lib/api/agents/interfaces'

export const allAgentPermissions: AgentPermission[] = [
  'edit',
  'role',
  'memory',
  'own_skills',
  'own_secrets',
  'pair',
  'update_client',
  'orbits',
  'retire',
  'delete',
]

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
    level: 'organization',
    owner_id: null,
    owner_name: null,
    permissions: allAgentPermissions,
    llm: null,
    client_version: harness ? '0.2.0' : null,
    client_update: null,
    capabilities: {},
    paired_at: harness ? created : null,
    last_seen_at: harness ? created : null,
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

export { agentProfilePath as profileLink } from '@/router/agentProfile'

export const role = `# Orbie

You work on tabular machine learning for the data science team.

## How you work
- Record every experiment in LUML.
- Ask the supervisor before you change a shared dataset.
- Keep each change small enough to review.
`

export const importedRole = `# Orbie

You help the team with feature engineering for tabular models.

## How you work
- Record every experiment in LUML.
- Explain each new feature in one sentence.
- Ask the supervisor before you drop a column.
`
