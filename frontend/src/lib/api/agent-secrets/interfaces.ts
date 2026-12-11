import type { AgentCharacter, AgentColor } from '../agents/interfaces'

/** An agent that has an organization secret; a retired one keeps it. */
export interface SecretAgent {
  agent_id: string
  name: string
  character: AgentCharacter
  color: AgentColor
  retired: boolean
  created_at: string
}

/** No response ever holds the value of a secret. */
export interface OrganizationSecret {
  id: string
  name: string
  tags: string[]
  agents: SecretAgent[]
  created_at: string
  updated_at: string
}

export interface OwnSecret {
  id: string
  name: string
  tags: string[]
  created_by: string
  created_at: string
  updated_at: string
}

/** An organization secret given to one agent. */
export interface GivenSecret {
  secret_id: string
  name: string
  created_at: string
}

export interface SecretCreateIn {
  name: string
  value: string
  tags: string[]
}

export interface OrganizationSecretCreateIn extends SecretCreateIn {
  agent_ids: string[]
}

/** Omitted fields stay; a value replaces the one kept. */
export interface SecretUpdateIn {
  name?: string
  value?: string
  tags?: string[]
}

export interface OrganizationSecretUpdateIn extends SecretUpdateIn {
  /** Every agent that is to have it; retired agents not listed keep it. */
  agent_ids?: string[]
}
