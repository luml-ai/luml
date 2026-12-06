import {
  PermissionEnum,
  type Member,
  type Organization,
  type OrganizationDetails,
  type Orbit,
} from '@/lib/api/api.interfaces'
import { codie, lumen, notPairedAgent, orbie } from '@/stories/agents/fixtures'
import { OrganizationRoleEnum as Role } from '@/components/organizations/organization.interfaces'
import { BucketTypeEnum, type BucketSecret } from '@/lib/api/bucket-secrets/interfaces'

export interface MembersScene {
  narrow?: boolean
  plan?: 'light' | 'plus' | 'pro' | 'scale'
  many?: boolean
  noBucket?: boolean
  atLimit?: boolean
  retired?: boolean
  pairing?: 'empty' | 'created'
}

const id = 'b81f0a31-9df5-4da9-b900-79ada8247c2d'
const created = new Date('2026-03-12T12:00:00Z')
const people = [
  ['Maya Chen', '2026-03-12', Role.owner],
  ['Daniel Ortiz', '2026-04-02', Role.admin],
  ['Priya Nair', '2026-06-18', Role.member],
  ['Tomas Weber', '2026-10-03', Role.member],
] as const
const plans = {
  scale: [10, 3, 5, 3, 10, 42, 1000, 10],
  light: [1, 1, 1, 1, 1, 12, 50, 1],
  plus: [3, 1, 1, 1, 2, 120, 300, 1],
  pro: [5, 1, 1, 3, 5, 410, 1000, 1],
} as const

export function sceneData(scene: MembersScene) {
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
    role: Role.owner,
    created_at: created,
    updated_at: created,
    members_count: count,
    permissions: {
      agent: [PermissionEnum.list, PermissionEnum.create, PermissionEnum.update],
      organization: [PermissionEnum.read],
      orbit: [],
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
  const orbit = { id: 'churn', name: 'Churn prediction', organization_id: id } as Orbit
  const base = { organization_id: id, bucket_secret_id: bucket.id }
  const newAgent = { ...notPairedAgent, ...base }
  const roster = [orbie, lumen, codie].map((agent) => ({
    ...agent,
    ...base,
    status: scene.retired && agent.id === lumen.id ? ('retired' as const) : agent.status,
  }))
  const agents =
    scene.pairing === 'created'
      ? [newAgent]
      : scene.noBucket || scene.pairing === 'empty'
        ? []
        : roster.slice(0, defaultAgents)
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
    orbits: scene.noBucket ? [] : [orbit],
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
