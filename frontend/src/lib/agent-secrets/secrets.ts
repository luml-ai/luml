import type { ListedAgent, OrganizationAgent } from '@/lib/api/agents/interfaces'
import type { OrganizationSecret, OwnSecret, SecretAgent } from '@/lib/api/agent-secrets/interfaces'
import { listNames, type ConfirmText } from '@/lib/skills/skill-versions'

/** A harness passes the name on as an environment variable. */
export const SECRET_NAME_PATTERN = /^[A-Za-z_][A-Za-z0-9_]*$/
export const SECRET_NAME_MAX = 255
export const SECRET_VALUE_MAX = 8192

export function secretNameError(name: string): string | null {
  if (name.length > SECRET_NAME_MAX) return `Use at most ${SECRET_NAME_MAX} characters.`
  if (name && !SECRET_NAME_PATTERN.test(name))
    return 'Use letters, digits and _, and do not start with a digit.'
  return null
}

/** Agents that can be given a secret: active and declared `secrets` when they paired. */
export function takesSecrets(agent: OrganizationAgent): boolean {
  return (
    (agent.status === 'online' || agent.status === 'offline') &&
    agent.capabilities.secrets?.version === 1
  )
}

/** An agent with a secret as agent lists show it, with its status and harness when known. */
export function listedSecretAgent(agent: SecretAgent, agents: OrganizationAgent[]): ListedAgent {
  const known = agents.find((item) => item.id === agent.agent_id)
  return {
    id: agent.agent_id,
    name: agent.name,
    character: agent.character,
    color: agent.color,
    status: agent.retired ? 'retired' : (known?.status ?? 'offline'),
    harness: known?.harness ?? null,
  }
}

/** A retired agent keeps the secret silently, so the confirm never names it. */
export function deleteSecretText(secret: Pick<OrganizationSecret, 'name' | 'agents'>): ConfirmText {
  const agents = secret.agents.filter((agent) => !agent.retired).map((agent) => agent.name)
  return {
    header: `Delete ${secret.name}?`,
    message: agents.length
      ? `It is deleted from the organization and from the agents it is assigned to: ${listNames(agents)}.`
      : 'It is deleted from the organization.',
  }
}

export function removedAgentsWarning(
  removed: string[],
  secretName: string,
): { title: string; description: string } | null {
  if (!removed.length) return null
  const one = removed.length === 1
  return {
    title: `${listNames(removed)} ${one ? 'has' : 'have'} ${secretName}.`,
    description: `Once saved, ${one ? removed[0] : 'they'} ${one ? 'loses' : 'lose'} it.`,
  }
}

/** Says who added the own secrets that the viewer may only read by name. */
export function namesOnlyNote(secrets: OwnSecret[], agent: OrganizationAgent): string {
  const authors = [...new Set(secrets.map((secret) => secret.created_by).filter(Boolean))]
  if (!authors.length && agent.owner_name) authors.push(agent.owner_name)
  return authors.length
    ? `Added by ${listNames(authors)}. Only the names are shown.`
    : 'Only the names are shown.'
}
