import {
  PermissionEnum,
  type Member,
  type Organization,
  type OrganizationDetails,
  type Orbit,
} from '@/lib/api/api.interfaces'
import { allAgentPermissions, codie, lumen, notPairedAgent, orbie } from '@/stories/agents/fixtures'
import type {
  AgentPermission,
  AgentStatusValue,
  OrganizationAgent,
  AgentMemory,
} from '@/lib/api/agents/interfaces'
import { OrganizationRoleEnum as Role } from '@/components/organizations/organization.interfaces'
import { OrbitRoleEnum } from '@/components/orbits/orbits.interfaces'
import { BucketTypeEnum, type BucketSecret } from '@/lib/api/bucket-secrets/interfaces'

export interface OrganizationScene {
  memory?: Partial<AgentMemory>
  role?: string
  orbits?: boolean
  narrow?: boolean
  plan?: 'light' | 'plus' | 'pro' | 'scale'
  many?: boolean
  noBucket?: boolean
  atLimit?: boolean
  retired?: boolean
  pairing?: 'empty' | 'created'
  profile?: AgentStatusValue | 'new'
  clientUpdate?: NonNullable<OrganizationAgent['client_update']>['status']
  level?: 'orbit' | 'personal'
  viewer?: 'orbit-admin' | 'user'
}

const id = 'b81f0a31-9df5-4da9-b900-79ada8247c2d'
const created = new Date('2026-03-12T12:00:00Z')
const people = [
  ['Maya Chen', '2026-03-12', Role.owner],
  ['Daniel Ortiz', '2026-04-02', Role.admin],
  ['Priya Nair', '2026-06-18', Role.member],
  ['Tomas Weber', '2026-10-03', Role.member],
] as const
const orbitLevel = { level: 'orbit', owner_id: 'churn', owner_name: 'Churn prediction' } as const
const personalLevel = { level: 'personal', owner_id: '2', owner_name: 'Priya Nair' } as const
// Nobody may add an orbit-level agent to orbits, and the user of a personal agent may not either.
const allButOrbits = allAgentPermissions.filter((permission) => permission !== 'orbits')
const viewerPermissions: Record<NonNullable<OrganizationScene['viewer']>, AgentPermission[]> = {
  'orbit-admin': ['role', 'memory', 'pair'],
  user: allButOrbits,
}
const plans = {
  scale: [10, 3, 5, 3, 10, 42, 1000, 10],
  light: [1, 1, 1, 1, 1, 12, 50, 1],
  plus: [3, 1, 1, 1, 2, 120, 300, 1],
  pro: [5, 1, 1, 3, 5, 410, 1000, 1],
} as const

export function sceneData(scene: OrganizationScene) {
  const plan = scene.plan ?? (scene.pairing ? 'light' : 'scale')
  const [
    users,
    orbitsUsed,
    orbits,
    satellitesUsed,
    satellites,
    artifactsUsed,
    artifacts,
    defaultAgents,
  ] = plans[plan]
  const count = scene.many ? 14 : Math.min(users, 4)
  const members: Member[] = Array.from({ length: count }, (_, index) => {
    const [full_name, date, role] = people[index % people.length]!
    return {
      id: String(index),
      organization_id: id,
      role,
      created_at: new Date(date + 'T12:00:00Z'),
      updated_at: null,
      user: {
        id: String(index),
        full_name,
        email: full_name.split(' ')[0]!.toLowerCase() + '@acme.dev',
        photo: '',
        disabled: false,
        has_api_key: false,
      },
    }
  })
  const organization: Organization = {
    id,
    name: 'Acme Analytics',
    logo: null,
    role: scene.viewer ? Role.member : Role.owner,
    created_at: created,
    updated_at: created,
    members_count: count,
    permissions: {
      agent: scene.viewer
        ? [PermissionEnum.list, PermissionEnum.read]
        : [
            PermissionEnum.list,
            PermissionEnum.read,
            PermissionEnum.create,
            PermissionEnum.update,
            PermissionEnum.delete,
          ],
      organization: [PermissionEnum.read],
      orbit: scene.orbits ? [PermissionEnum.create] : [],
    } as unknown as Organization['permissions'],
  }
  const bucket: BucketSecret = {
    id: 'eu-bucket',
    bucket_name: 'luml-artifacts-eu',
    type: BucketTypeEnum.s3,
    organization_id: id,
    endpoint: '',
    secure: true,
    cert_check: true,
    region: '',
    created_at: created,
    updated_at: created,
    orbits: [],
  }
  const orbit = {
    id: 'churn',
    name: 'Churn prediction',
    organization_id: id,
    created_at: created,
    total_members: 3,
    bucket_secret_id: bucket.id,
    ...(scene.viewer === 'orbit-admin' && { role: OrbitRoleEnum.admin }),
  } as Orbit
  const base = { organization_id: id, bucket_secret_id: bucket.id }
  const newAgent = { ...notPairedAgent, ...base }
  const roster = [orbie, { ...lumen, ...orbitLevel }, { ...codie, ...personalLevel }].map(
    (agent) => ({
      ...agent,
      ...base,
      status: scene.retired && agent.id === lumen.id ? ('retired' as const) : agent.status,
    }),
  )
  let agents: OrganizationAgent[] =
    scene.pairing === 'created'
      ? [newAgent]
      : scene.noBucket || scene.pairing === 'empty'
        ? []
        : roster.slice(0, defaultAgents)
  if (scene.profile) {
    const justPaired = scene.profile === 'new'
    const profile: OrganizationAgent =
      scene.profile === 'not_paired'
        ? { ...newAgent }
        : {
            ...(scene.level === 'orbit'
              ? { ...lumen, ...orbitLevel, permissions: allButOrbits }
              : scene.level === 'personal'
                ? { ...codie, ...personalLevel }
                : orbie),
            ...base,
            ...(scene.viewer && { permissions: viewerPermissions[scene.viewer] }),
            status: scene.profile === 'new' ? 'online' : scene.profile,
            llm: 'Claude Sonnet',
            client_version: scene.clientUpdate ? '1.4.2' : '1.5.0',
            client_update: scene.clientUpdate
              ? {
                  version: '1.5.0',
                  status: scene.clientUpdate,
                  reason:
                    scene.clientUpdate === 'failed'
                      ? 'the Prisma client could not write to its install folder.'
                      : null,
                }
              : null,
            capabilities: scene.memory
              ? { memory: { version: 1 } }
              : scene.clientUpdate
                ? { update: { version: 1 } }
                : {},
            paired_at: justPaired ? '2026-11-12T12:00:00Z' : '2026-11-03T12:00:00Z',
            last_seen_at: justPaired ? '2026-11-12T12:00:00Z' : '2026-11-08T18:42:00Z',
          }
    profile.id = '3d9c47a2-6b1e-4f08-9c52-a17e04d6b8f3'
    agents = [profile]
  }
  const used = agents.filter((agent) => agent.status !== 'retired').length
  const limits = [
    ['members', 'users', count, users],
    ['orbits', 'orbits', scene.noBucket ? 0 : orbitsUsed, orbits],
    ['satellites', 'satellites', satellitesUsed, satellites],
    ['artifacts', 'artifacts', artifactsUsed, artifacts],
    ['agents', 'agents', used, scene.atLimit ? used : defaultAgents],
  ] as const
  const details: OrganizationDetails = {
    ...organization,
    members,
    invites: [],
    orbits: scene.noBucket
      ? []
      : scene.profile
        ? [
            orbit,
            { ...orbit, id: 'demand', name: 'Demand forecast' },
            { ...orbit, id: 'fraud', name: 'Fraud detection' },
            { ...orbit, id: 'pricing', name: 'Pricing models' },
            { ...orbit, id: 'support', name: 'Support triage' },
          ]
        : scene.orbits
          ? [
              orbit,
              {
                ...orbit,
                id: 'demand',
                name: 'Demand forecasting',
                created_at: new Date('2026-07-28T12:00:00Z'),
              },
              {
                ...orbit,
                id: 'fraud',
                name: 'Fraud detection',
                total_members: 2,
                created_at: new Date('2026-08-04T12:00:00Z'),
              },
            ]
          : [orbit],
    total_members: count,
    members_limit: users,
    orbits_limit: orbits,
    satellites_limit: satellites,
    artifacts_limit: artifacts,
    total_orbits: scene.noBucket ? 0 : orbitsUsed,
    total_artifacts: artifactsUsed,
    total_satellites: satellitesUsed,
    managed_relay_sessions_limit: 1,
    own_relay_sessions_limit: 1,
    members_by_role: {
      owner: members.filter((m) => m.role === Role.owner).length,
      admin: members.filter((m) => m.role === Role.admin).length,
      member: members.filter((m) => m.role === Role.member).length,
    },
    usage_limits: limits.map(([name, label, used, limit]) => ({
      name,
      label: label + ' limit per organization',
      used,
      limit,
    })),
  }
  return { organization, details, bucket, orbit, newAgent, agents }
}
