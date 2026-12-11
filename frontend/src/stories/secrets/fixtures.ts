import type { OrganizationAgent } from '@/lib/api/agents/interfaces'
import type {
  GivenSecret,
  OrganizationSecret,
  OwnSecret,
  SecretAgent,
} from '@/lib/api/agent-secrets/interfaces'
import { PROFILE_ID, sceneAgents } from '../skills/fixtures'

export interface SecretsScene {
  page: 'secrets' | 'profile'
  /** The organization has no secret yet. */
  empty?: boolean
  /** Seven agents have GITHUB_TOKEN. */
  many?: boolean
  /** Lumen is retired and still has GITHUB_TOKEN. */
  retiredLumen?: boolean
  /** The profile shows a retired Orbie. */
  retiredProfile?: boolean
  /** Orbie paired without the secrets capability. */
  undeclared?: boolean
  /** The level of the profile's agent, Orbie; organization unless said otherwise. */
  level?: 'orbit' | 'personal'
  /** Who looks: an organization admin unless said otherwise. */
  viewer?: 'orbit-admin' | 'user'
}

export function secretSceneAgents(scene: SecretsScene): OrganizationAgent[] {
  const agents = sceneAgents({ ...scene, page: 'profile' })
  if (scene.undeclared) agents[0] = { ...agents[0]!, capabilities: { skills: { version: 1 } } }
  return agents
}

export interface SecretRecord {
  secret: Omit<OrganizationSecret, 'agents'>
  /** Who has the secret and since when. */
  agents: { agentId: string; added: string }[]
}

const day = (date: string) => `2026-${date}T12:00:00Z`

export function sceneSecrets(scene: SecretsScene, agents: OrganizationAgent[]): SecretRecord[] {
  if (scene.empty) return []
  const [orbieAgent, lumenAgent, codieAgent, ...others] = agents
  return [
    {
      secret: {
        id: 'github-token',
        name: 'GITHUB_TOKEN',
        tags: ['repo'],
        created_at: day('10-28'),
        updated_at: day('11-02'),
      },
      agents: [
        { agentId: orbieAgent!.id, added: day('11-03') },
        { agentId: codieAgent!.id, added: day('11-02') },
        ...(scene.retiredLumen ? [{ agentId: lumenAgent!.id, added: day('11-01') }] : []),
        ...others.map((agent) => ({ agentId: agent.id, added: day('11-04') })),
      ],
    },
    {
      secret: {
        id: 'warehouse-readonly',
        name: 'WAREHOUSE_READONLY',
        tags: ['data'],
        created_at: day('11-05'),
        updated_at: day('11-05'),
      },
      agents: [{ agentId: orbieAgent!.id, added: day('11-05') }],
    },
    {
      secret: {
        id: 'slack-webhook',
        name: 'SLACK_WEBHOOK',
        tags: [],
        created_at: day('11-08'),
        updated_at: day('11-08'),
      },
      agents: [],
    },
  ]
}

/** WANDB_API_KEY: Orbie's own secret, added by the user of a personal Orbie. */
export function sceneOwnSecrets(): OwnSecret[] {
  return [
    {
      id: 'wandb-api-key',
      name: 'WANDB_API_KEY',
      tags: [],
      created_by: 'Priya Nair',
      created_at: day('11-08'),
      updated_at: day('11-08'),
    },
  ]
}

export function organizationSecret(
  record: SecretRecord,
  agents: OrganizationAgent[],
): OrganizationSecret {
  return {
    ...record.secret,
    agents: record.agents.flatMap(({ agentId, added }): SecretAgent[] => {
      const agent = agents.find((item) => item.id === agentId)
      if (!agent) return []
      const { name, character, color, status } = agent
      return [
        {
          agent_id: agentId,
          name,
          character,
          color,
          retired: status === 'retired',
          created_at: added,
        },
      ]
    }),
  }
}

export function givenSecrets(records: SecretRecord[], agentId = PROFILE_ID): GivenSecret[] {
  return records.flatMap((record) => {
    const entry = record.agents.find((item) => item.agentId === agentId)
    return entry
      ? [{ secret_id: record.secret.id, name: record.secret.name, created_at: entry.added }]
      : []
  })
}
