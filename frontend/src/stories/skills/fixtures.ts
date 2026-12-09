import { ArtifactStatusEnum, ArtifactTypeEnum, type Artifact } from '@/lib/api/artifacts/interfaces'
import type { OrganizationAgent } from '@/lib/api/agents/interfaces'
import type { TrackStage } from '@/lib/api/orbit-tracks/interfaces'
import type { Skill, SkillAgent, SkillVersion } from '@/lib/api/organization-skills/interfaces'
import { allAgentPermissions, codie, lumen, manyAgents, orbie } from '@/stories/agents/fixtures'
import { fileIndex, skillMembers } from '@/stories/registry/fixtures'

export const ORGANIZATION_ID = 'b81f0a31-9df5-4da9-b900-79ada8247c2d'
export const PROFILE_ID = '3d9c47a2-6b1e-4f08-9c52-a17e04d6b8f3'

export interface SkillsScene {
  page: 'skills' | 'skill' | 'version' | 'version-files' | 'profile' | 'own-skill' | 'own-version'
  /** The bucket for skills: chosen unless said otherwise. */
  bucket?: 'missing' | 'none'
  /** Seven agents have feature-review. */
  many?: boolean
  /** Lumen is retired and still has feature-review. */
  retiredLumen?: boolean
  /** The profile shows a retired Orbie. */
  retiredProfile?: boolean
  /** Orbie already has every skill of the organization. */
  allGiven?: boolean
  /** The level of the profile's agent, Orbie; organization unless said otherwise. */
  level?: 'orbit' | 'personal'
  /** Who looks: an organization admin unless said otherwise. */
  viewer?: 'orbit-admin' | 'user'
}

/** What the viewer may do with the profile's agent, as "Who may do what" grants it. */
function profilePermissions(scene: SkillsScene): OrganizationAgent['permissions'] {
  if (scene.viewer === 'orbit-admin') return ['role', 'memory', 'own_skills', 'own_secrets', 'pair']
  if (scene.viewer === 'user' || scene.level === 'orbit')
    return allAgentPermissions.filter((permission) => permission !== 'orbits')
  if (scene.level === 'personal')
    return allAgentPermissions.filter(
      (permission) => permission !== 'own_skills' && permission !== 'own_secrets',
    )
  return allAgentPermissions
}

function profileLevel(scene: SkillsScene): Partial<OrganizationAgent> {
  if (scene.level === 'orbit')
    return { level: 'orbit', owner_id: 'churn', owner_name: 'Churn prediction' }
  if (scene.level === 'personal')
    return { level: 'personal', owner_id: 'priya', owner_name: 'Priya Nair' }
  return {}
}

const daysAgo = (days: number) => new Date(Date.now() - days * 86_400_000).toISOString()
const declared = { version: 1 }

export function sceneAgents(scene: SkillsScene): OrganizationAgent[] {
  const base = {
    organization_id: ORGANIZATION_ID,
    capabilities: { skills: declared, secrets: declared },
  }
  const roster = [
    {
      ...orbie,
      ...base,
      ...profileLevel(scene),
      id: PROFILE_ID,
      permissions: profilePermissions(scene),
    },
    { ...lumen, ...base, ...(scene.retiredLumen && { status: 'retired' as const }) },
    { ...codie, ...base },
  ]
  if (scene.retiredProfile) roster[0] = { ...roster[0]!, status: 'retired' }
  if (!scene.many) return roster
  return [...roster, ...manyAgents.slice(2).map((agent) => ({ ...agent, ...base }))]
}

function stage(trackId: string, id: string, name: string, used: boolean): TrackStage {
  return {
    id,
    track_id: trackId,
    name,
    is_used: used,
    created_at: '2026-10-20T09:13:08Z',
    updated_at: null,
  }
}

function artifact(id: string, created: string, description: string, size: number): Artifact {
  return {
    id,
    type: ArtifactTypeEnum.skill,
    collection_id: '',
    collection_name: '',
    file_name: 'feature-review.luml',
    name: 'feature-review',
    description,
    extra_values: {},
    manifest: JSON.parse(skillMembers['manifest.json']!),
    file_hash: 'hash',
    file_index: fileIndex(skillMembers),
    bucket_location: 'location',
    size,
    unique_identifier: id,
    tags: ['features', 'review'],
    status: ArtifactStatusEnum.uploaded,
    created_at: created,
    created_by_user: 'Maya Chen',
    updated_at: created,
    deployments: [],
  }
}

export interface SkillRecord {
  skill: Omit<Skill, 'agents' | 'total_versions' | 'latest_version'>
  versions: Omit<SkillVersion, 'used_by'>[]
  /** Who has the skill: a followed stage or a pinned version. */
  agents: { agentId: string; stageId: string | null; versionId: string | null; added: string }[]
}

function version(
  skillId: string,
  id: string,
  number: number,
  stageId: string | null,
  stages: TrackStage[],
  item: Artifact,
): Omit<SkillVersion, 'used_by'> {
  return {
    id,
    skill_id: skillId,
    version: number,
    stage_id: stageId,
    stage_name: stages.find((stage) => stage.id === stageId)?.name ?? null,
    added_by: 'Maya Chen',
    created_at: item.created_at,
    artifact: item,
  }
}

export function sceneSkills(scene: SkillsScene, agents: OrganizationAgent[]): SkillRecord[] {
  const [orbieAgent, lumenAgent, codieAgent, ...others] = agents
  const reviewStages = [
    stage('feature-review', 'review-production', 'Production', true),
    stage('feature-review', 'review-staging', 'Staging', true),
  ]
  const review: SkillRecord = {
    skill: {
      id: 'feature-review',
      name: 'feature-review',
      description: 'Review a feature table for leakage and drift',
      created_at: '2026-10-20T09:13:08Z',
      updated_at: daysAgo(8),
      stages: reviewStages,
    },
    versions: [
      version(
        'feature-review',
        'sv4',
        4,
        'review-staging',
        reviewStages,
        artifact(
          '5d0c7e12-9a4b-4f3e-8c61-2b7f90ad4e15',
          '2026-11-12T15:20:11',
          'Checks target leakage across joins.',
          7270,
        ),
      ),
      version(
        'feature-review',
        'sv3',
        3,
        'review-production',
        reviewStages,
        artifact(
          'c2a81f6d-3e57-4b90-a4d2-71e6f0b3c958',
          '2026-11-05T10:42:37',
          'Adds a drift check per feature.',
          6349,
        ),
      ),
      version(
        'feature-review',
        'sv2',
        2,
        null,
        reviewStages,
        artifact(
          '8f41b3a0-6c2d-4e75-9a13-0b7d2c5e8f61',
          '2026-10-28T16:05:52',
          'Reports missing values per column.',
          5529,
        ),
      ),
      version(
        'feature-review',
        'sv1',
        1,
        null,
        reviewStages,
        artifact(
          '1b96e4c7-d205-4a83-b1f6-3e9c0a7d5b24',
          '2026-10-20T09:13:08',
          'First version.',
          3994,
        ),
      ),
    ],
    agents: [
      { agentId: orbieAgent!.id, stageId: null, versionId: 'sv3', added: '2026-11-05T12:00:00Z' },
      {
        agentId: codieAgent!.id,
        stageId: 'review-staging',
        versionId: 'sv4',
        added: '2026-11-07T12:00:00Z',
      },
      ...(scene.retiredLumen
        ? [
            {
              agentId: lumenAgent!.id,
              stageId: null,
              versionId: 'sv2',
              added: '2026-11-04T12:00:00Z',
            },
          ]
        : []),
      ...others.map((agent) => ({
        agentId: agent.id,
        stageId: 'review-production',
        versionId: 'sv3',
        added: '2026-11-10T12:00:00Z',
      })),
    ],
  }
  const backtestingStages = [
    stage('forecast-backtesting', 'backtesting-production', 'Production', true),
    stage('forecast-backtesting', 'backtesting-staging', 'Staging', false),
  ]
  const backtesting: SkillRecord = {
    skill: {
      id: 'forecast-backtesting',
      name: 'forecast-backtesting',
      description: 'Backtests a forecast on rolling windows and reports the error per horizon.',
      created_at: '2026-10-30T12:00:00Z',
      updated_at: daysAgo(15),
      stages: backtestingStages,
    },
    versions: [
      version(
        'forecast-backtesting',
        'fb2',
        2,
        'backtesting-production',
        backtestingStages,
        artifact(
          '9a3f6c21-8e4d-4b70-a2c9-5f1e7d0b3a86',
          '2026-11-06T11:02:45',
          'Reports the error per horizon.',
          4915,
        ),
      ),
      version(
        'forecast-backtesting',
        'fb1',
        1,
        null,
        backtestingStages,
        artifact(
          '4d7b2e90-1c56-4f83-9e0a-6b8c3d5f2a17',
          '2026-10-30T14:47:19',
          'Backtests a forecast on rolling windows.',
          4198,
        ),
      ),
    ],
    agents: [
      {
        agentId: orbieAgent!.id,
        stageId: 'backtesting-production',
        versionId: 'fb2',
        added: '2026-11-06T12:00:00Z',
      },
    ],
  }
  const sqlStages = [
    stage('sql-style', 'sql-production', 'Production', true),
    stage('sql-style', 'sql-staging', 'Staging', false),
  ]
  const sql: SkillRecord = {
    skill: {
      id: 'sql-style',
      name: 'sql-style',
      description: 'Writes SQL in the style of the data team.',
      created_at: '2026-11-01T12:00:00Z',
      updated_at: daysAgo(20),
      stages: sqlStages,
    },
    versions: [
      version(
        'sql-style',
        'sq2',
        2,
        'sql-production',
        sqlStages,
        artifact(
          '6e2b9d40-7c13-4a58-b0f2-8d4c1e9a3b75',
          '2026-11-03T09:30:00',
          'Adds the naming rules.',
          3120,
        ),
      ),
      version(
        'sql-style',
        'sq1',
        1,
        null,
        sqlStages,
        artifact(
          '2f8c5a17-4b90-4e63-a1d8-7c0e3b6f9d42',
          '2026-11-01T12:00:00',
          'First version.',
          2840,
        ),
      ),
    ],
    agents: scene.allGiven
      ? [
          {
            agentId: orbieAgent!.id,
            stageId: null,
            versionId: 'sq2',
            added: '2026-11-08T12:00:00Z',
          },
        ]
      : [],
  }
  return [review, backtesting, sql]
}

export function skillAgent(
  record: SkillRecord,
  assignment: SkillRecord['agents'][number],
  agents: OrganizationAgent[],
  withRetired = false,
): SkillAgent | null {
  const agent = agents.find((item) => item.id === assignment.agentId)
  if (!agent || (agent.status === 'retired' && !withRetired)) return null
  const stageVersion = assignment.stageId
    ? record.versions.find((item) => item.stage_id === assignment.stageId)
    : undefined
  const versionId = stageVersion?.id ?? assignment.versionId
  return {
    agent_id: agent.id,
    name: agent.name,
    character: agent.character,
    color: agent.color,
    stage_id: assignment.stageId,
    stage_name: record.skill.stages.find((item) => item.id === assignment.stageId)?.name ?? null,
    version_id: versionId,
    version: record.versions.find((item) => item.id === versionId)?.version ?? null,
    created_at: assignment.added,
  }
}

/** A `.luml` skill artifact as an uncompressed tar archive. */
export function skillArchive(members: Record<string, string>, name: string): File {
  const encoder = new TextEncoder()
  const chunks: Uint8Array<ArrayBuffer>[] = []
  for (const [path, text] of Object.entries(members)) {
    const data = encoder.encode(text)
    const header = new Uint8Array(512)
    header.set(encoder.encode(path).slice(0, 100), 0)
    header.set(encoder.encode(data.length.toString(8).padStart(11, '0') + '\0'), 124)
    header[156] = 0x30
    chunks.push(header, data, new Uint8Array((512 - (data.length % 512)) % 512))
  }
  chunks.push(new Uint8Array(1024))
  return new File(chunks, name)
}

export const featureReviewArchive = () => skillArchive(skillMembers, 'feature-review.luml')
export const notASkillArchive = () =>
  skillArchive({ 'notes.txt': 'Not a skill.' }, 'feature-notes.luml')

/** churn-feature-notes: Orbie's own skill, pinned to v2. */
export function sceneOwnSkills(): SkillRecord[] {
  const stages = [
    stage('churn-feature-notes', 'notes-production', 'Production', false),
    stage('churn-feature-notes', 'notes-staging', 'Staging', false),
  ]
  const notes = (id: string, created: string, description: string, size: number) => ({
    ...artifact(id, created, description, size),
    file_name: 'churn-feature-notes.luml',
    name: 'churn-feature-notes',
  })
  return [
    {
      skill: {
        id: 'churn-feature-notes',
        name: 'churn-feature-notes',
        description: 'Notes on the churn features for Orbie only',
        created_at: '2026-11-08T12:00:00Z',
        updated_at: daysAgo(3),
        stages,
      },
      versions: [
        version(
          'churn-feature-notes',
          'cn2',
          2,
          null,
          stages,
          notes(
            '0a6d3f58-2b91-4c7e-8f05-d93b1e64a7c2',
            '2026-11-09T10:15:00',
            'Adds tenure.',
            2210,
          ),
        ),
        version(
          'churn-feature-notes',
          'cn1',
          1,
          null,
          stages,
          notes(
            '7c1e5b93-4d08-4a26-b3f7-61e9a0c2d845',
            '2026-11-08T12:00:00',
            'First notes.',
            1830,
          ),
        ),
      ],
      agents: [
        { agentId: PROFILE_ID, stageId: null, versionId: 'cn2', added: '2026-11-09T12:00:00Z' },
      ],
    },
  ]
}
