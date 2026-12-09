import type { RouteLocationRaw } from 'vue-router'
import type { OrganizationAgent } from '@/lib/api/agents/interfaces'
import type { AgentSkill, Skill, SkillScope } from '@/lib/api/organization-skills/interfaces'

export interface SkillPageLinks {
  /** The breadcrumb between the organization and the skill: Skills, or the agent. */
  parent: { label: string | undefined; route: string }
  skill: RouteLocationRaw
  version: (versionId: string) => RouteLocationRaw
  overviewRoute: string
  filesRoute: string
  /** The viewer may change this own skill: it has `own_skills` on an active agent. */
  canEditOwn: boolean
}

/** Where the pages of a skill lead: the organization's skill, or an own skill of an agent. */
export function skillPageLinks(
  { organizationId, agentId }: SkillScope,
  skillId: string,
  owner?: OrganizationAgent,
): SkillPageLinks {
  const prefix = agentId ? 'agent-own-skill' : 'organization-skill'
  const params = agentId ? { organizationId, agentId, skillId } : { organizationId, skillId }
  return {
    parent: agentId
      ? { label: owner?.name, route: `/organization/${organizationId}/agent/${agentId}` }
      : { label: 'Skills', route: `/organization/${organizationId}/skills` },
    skill: { name: prefix, params },
    version: (versionId) => ({ name: `${prefix}-version`, params: { ...params, versionId } }),
    overviewRoute: `${prefix}-version`,
    filesRoute: `${prefix}-version-files`,
    canEditOwn:
      !!owner &&
      (owner.status === 'online' || owner.status === 'offline') &&
      owner.permissions.includes('own_skills'),
  }
}

/** What the agent gets of its own skill, as the profile lists it. */
export function ownSkillOf(skill: Skill, owner: OrganizationAgent): AgentSkill | null {
  const held = skill.agents.find((agent) => agent.agent_id === owner.id)
  if (!held) return null
  return {
    skill_id: skill.id,
    name: skill.name,
    description: skill.description,
    stage_id: held.stage_id,
    stage_name: held.stage_name,
    version_id: held.version_id,
    version: held.version,
    created_at: held.created_at,
  }
}
