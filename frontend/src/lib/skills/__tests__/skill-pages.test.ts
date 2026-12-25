import { describe, expect, it } from 'vitest'
import type { OrganizationAgent } from '@/lib/api/agents/interfaces'
import type { Skill } from '@/lib/api/organization-skills/interfaces'
import { allAgentPermissions, orbie } from '@/stories/agents/fixtures'
import { ownSkillOf, skillPageLinks } from '../skill-pages'

const owner: OrganizationAgent = { ...orbie, permissions: allAgentPermissions }

describe('skillPageLinks', () => {
  it('leads an organization skill through Skills', () => {
    const links = skillPageLinks({ organizationId: 'acme' }, 'review')
    expect(links.parent).toEqual({ label: 'Skills', route: '/organization/acme/skills' })
    expect(links.version('v3')).toEqual({
      name: 'organization-skill-version',
      params: { organizationId: 'acme', skillId: 'review', versionId: 'v3' },
    })
    expect(links.filesRoute).toBe('organization-skill-version-files')
    expect(links.canEditOwn).toBe(false)
  })

  it('leads an own skill through the agent in place of Skills', () => {
    const links = skillPageLinks({ organizationId: 'acme', agentId: owner.id }, 'notes', owner)
    expect(links.parent).toEqual({ label: 'Orbie', route: `/organization/acme/agent/${owner.id}` })
    expect(links.skill).toEqual({
      name: 'agent-own-skill',
      params: { organizationId: 'acme', agentId: owner.id, skillId: 'notes' },
    })
    expect(links.overviewRoute).toBe('agent-own-skill-version')
    expect(links.canEditOwn).toBe(true)
  })

  it('keeps own skills read-only without the right or on a retired agent', () => {
    const scope = { organizationId: 'acme', agentId: owner.id }
    const readOnly = { ...owner, permissions: owner.permissions.filter((p) => p !== 'own_skills') }
    expect(skillPageLinks(scope, 'notes', readOnly).canEditOwn).toBe(false)
    expect(skillPageLinks(scope, 'notes', { ...owner, status: 'retired' }).canEditOwn).toBe(false)
  })
})

describe('ownSkillOf', () => {
  const skill: Skill = {
    id: 'notes',
    name: 'churn-notes',
    description: 'Notes',
    created_at: '2026-11-09T12:00:00Z',
    updated_at: '2026-11-09T12:00:00Z',
    total_versions: 2,
    latest_version: 2,
    stages: [],
    agents: [
      {
        agent_id: owner.id,
        name: 'Orbie',
        character: 'orbie',
        color: 'blue',
        stage_id: null,
        stage_name: null,
        version_id: 'n2',
        version: 2,
        created_at: '2026-11-09T12:00:00Z',
      },
    ],
  }

  it('is what the agent gets of the skill', () => {
    expect(ownSkillOf(skill, owner)).toMatchObject({
      skill_id: 'notes',
      name: 'churn-notes',
      version_id: 'n2',
      version: 2,
    })
    expect(ownSkillOf({ ...skill, agents: [] }, owner)).toBeNull()
  })
})
