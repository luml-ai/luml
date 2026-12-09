import { describe, expect, it } from 'vitest'
import { ArtifactStatusEnum } from '@/lib/api/artifacts/interfaces'
import type { TrackStage } from '@/lib/api/orbit-tracks/interfaces'
import type { SkillAgent, SkillVersion } from '@/lib/api/organization-skills/interfaces'
import { codie, lumen, orbie } from '@/stories/agents/fixtures'
import {
  agentChoice,
  choicePayload,
  defaultChoice,
  deleteSkillText,
  deleteVersionsText,
  describeChoice,
  listNames,
  takesSkills,
  versionGroups,
  versionsInUseText,
} from '../skill-versions'

const stage = (id: string, name: string) => ({ id, name }) as TrackStage
const production = stage('prod', 'Production')
const staging = stage('staging', 'Staging')

function agent(name: string, stageId: string | null, versionId: string | null): SkillAgent {
  return {
    agent_id: name.toLowerCase(),
    name,
    character: 'orbie',
    color: 'blue',
    stage_id: stageId,
    stage_name: stageId === 'staging' ? 'Staging' : stageId ? 'Production' : null,
    version_id: versionId,
    version: null,
    created_at: '2026-11-05T12:00:00Z',
  }
}

function version(
  number: number,
  stageId: string | null = null,
  usedBy: SkillAgent[] = [],
  status = ArtifactStatusEnum.uploaded,
): SkillVersion {
  return {
    id: `v${number}`,
    skill_id: 'feature-review',
    version: number,
    stage_id: stageId,
    stage_name: null,
    added_by: 'Maya Chen',
    created_at: '2026-11-05T12:00:00Z',
    artifact: { status } as SkillVersion['artifact'],
    used_by: usedBy,
  }
}

describe('defaultChoice', () => {
  it('follows Production when an uploaded version has it', () => {
    const versions = [version(4, 'staging'), version(3, 'prod'), version(2)]
    expect(defaultChoice(versions, [production, staging])).toBe('stage:prod')
  })

  it('pins the latest uploaded version when no version is in Production', () => {
    const versions = [
      version(5, null, [], ArtifactStatusEnum.pending_upload),
      version(2),
      version(4),
    ]
    expect(defaultChoice(versions, [production])).toBe('version:v4')
  })

  it('ignores Production on a version that is not uploaded', () => {
    const versions = [version(3, 'prod', [], ArtifactStatusEnum.upload_failed), version(2)]
    expect(defaultChoice(versions, [production])).toBe('version:v2')
  })

  it('has nothing to give without an uploaded version', () => {
    expect(defaultChoice([], [production])).toBeNull()
  })
})

describe('versionGroups', () => {
  it('offers the stages on a version to follow and every uploaded version to pin', () => {
    const versions = [
      version(4, 'staging'),
      version(3),
      version(1, null, [], ArtifactStatusEnum.pending_upload),
    ]
    expect(versionGroups(versions, [production, staging])).toEqual([
      {
        label: 'Follow a stage',
        items: [{ key: 'stage:staging', kind: 'stage', label: 'Staging', version: 4 }],
      },
      {
        label: 'Pin a version',
        items: [
          { key: 'version:v4', kind: 'version', label: 'v4', version: 4 },
          { key: 'version:v3', kind: 'version', label: 'v3', version: 3 },
        ],
      },
    ])
  })

  it('leaves out the stage group when no version has a stage', () => {
    expect(versionGroups([version(1)], [production]).map((group) => group.label)).toEqual([
      'Pin a version',
    ])
  })
})

describe('choices', () => {
  it('reads an agent as following its stage or pinned to its version', () => {
    expect(agentChoice(agent('Codie', 'staging', 'v4'))).toBe('stage:staging')
    expect(agentChoice(agent('Orbie', null, 'v3'))).toBe('version:v3')
    expect(agentChoice(agent('Lumen', null, null))).toBeNull()
  })

  it('sends a stage or a version, never both', () => {
    expect(choicePayload('stage:staging')).toEqual({ stage_id: 'staging' })
    expect(choicePayload('version:v3')).toEqual({ version_id: 'v3' })
  })

  it('describes a followed stage with the version it is on now', () => {
    const versions = [version(4, 'staging'), version(3)]
    expect(describeChoice('stage:staging', versions, [staging])).toEqual({
      follows: 'Staging',
      version: 4,
    })
    expect(describeChoice('version:v3', versions, [staging])).toEqual({
      follows: null,
      version: 3,
    })
  })
})

describe('deleting versions', () => {
  it('names every selected version, newest first', () => {
    expect(deleteVersionsText([version(1), version(2)], 'feature-review')).toEqual({
      header: 'Delete v2 and v1?',
      message:
        'Their files are deleted. No agent uses them, and the other versions of feature-review stay.',
    })
    expect(deleteVersionsText([version(2)], 'feature-review').message).toContain('uses it,')
  })

  it('blocks a version an agent is pinned to and names that agent', () => {
    const versions = [version(3, 'prod', [agent('Orbie', null, 'v3')]), version(2)]
    expect(versionsInUseText(versions)).toEqual({
      header: 'v3 is in use',
      message:
        'Orbie uses it. Move them to another version in Skill settings first, then delete v3.',
    })
  })

  it('does not block a version that agents only follow a stage on', () => {
    expect(versionsInUseText([version(4, 'staging', [agent('Codie', 'staging', 'v4')])])).toBeNull()
  })
})

describe('deleteSkillText', () => {
  it('names the agents that lose the skill', () => {
    const skill = {
      name: 'feature-review',
      agents: [agent('Orbie', null, 'v3'), agent('Codie', 'staging', 'v4')],
    }
    expect(deleteSkillText(skill).message).toBe(
      'It is deleted with all its versions, from the organization and from the agents it is assigned to: Orbie and Codie.',
    )
    expect(deleteSkillText({ name: 'sql-style', agents: [] }).message).toBe(
      'It is deleted with all its versions.',
    )
  })
})

describe('listNames and takesSkills', () => {
  it('joins names as in a sentence', () => {
    expect(listNames(['Orbie'])).toBe('Orbie')
    expect(listNames(['Orbie', 'Codie', 'Pixel'])).toBe('Orbie, Codie and Pixel')
  })

  it('offers only active agents that declared skills', () => {
    const skills = { skills: { version: 1 } }
    expect(takesSkills({ ...orbie, capabilities: skills })).toBe(true)
    expect(takesSkills({ ...codie, capabilities: {} })).toBe(false)
    expect(takesSkills({ ...lumen, capabilities: skills, status: 'retired' })).toBe(false)
    expect(takesSkills({ ...lumen, capabilities: skills, status: 'not_paired' })).toBe(false)
    expect(takesSkills({ ...lumen, capabilities: { skills: { version: 2 } } })).toBe(false)
  })
})
