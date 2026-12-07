<template>
  <div v-if="ready && scene.narrow && !profileId" class="narrow"><OrganizationMembers /></div>
  <OrganizationPreviewShell v-else-if="ready" :owner="details.members[0]!.user">
    <AgentProfilePage v-if="profileId" :organization-id="organization.id" :agent-id="profileId" />
    <div v-else class="members-page">
      <OrganizationInfo />
      <OrganizationLimits
        class="limits"
        :rows="orgStore.usageLimits"
        :pending-invites="orgStore.organizationDetails?.invites.length"
      />
      <OrganizationTabs />
      <template v-if="scene.orbits">
        <OrganizationOrbits class="members" />
        <ConfirmDialog style="width: 21.75rem" />
      </template>
      <OrganizationMembers v-else class="members">
        <template v-if="memberLimitReached" #invite-member>
          <Button disabled>Invite member <Plus :size="14" /></Button>
        </template>
      </OrganizationMembers>
    </div>
  </OrganizationPreviewShell>
</template>

<script setup lang="ts">
import { computed, onBeforeUnmount, ref } from 'vue'
import { useRoute, useRouter } from 'vue-router'
import { spyOn } from 'storybook/test'
import { Button, ConfirmDialog, useToast } from 'primevue'
import { Plus } from '@lucide/vue'
import { SIDEBAR_SECTIONS } from '@/constants/constants'
import AgentProfilePage from '@/pages/organization/AgentProfilePage.vue'
import OrganizationInfo from '@/components/organizations/OrganizationInfo.vue'
import OrganizationLimits from '@/components/organizations/OrganizationLimits.vue'
import OrganizationMembers from '@/components/organizations/OrganizationMembers.vue'
import OrganizationOrbits from '@/components/organizations/OrganizationOrbits.vue'
import { orbitStoryMocks } from './orbitMocks'
import OrganizationTabs from '@/components/organizations/OrganizationTabs.vue'
import type { AgentPairingResponse } from '@/lib/api/agents'
import type { AgentMemory, AgentOrbit, OrganizationAgent } from '@/lib/api/agents/interfaces'
import { useOrganizationStore } from '@/stores/organization'
import { useOrbitsStore } from '@/stores/orbits'
import { api } from '@/lib/api'
import { role } from '../agents/fixtures'
import { GitHubService } from '@/lib/github/GitHubService'
import { sceneData, type OrganizationScene } from './fixtures'
import OrganizationPreviewShell from './OrganizationPreviewShell.vue'

const props = defineProps<{ scene: OrganizationScene }>()
const { organization, details, bucket, orbit, newAgent, agents } = sceneData(props.scene)
const orgStore = useOrganizationStore()
const orbitStore = useOrbitsStore()
const router = useRouter()
const route = useRoute()
const profileId = computed(() =>
  route.name === 'agent-profile' ? String(route.params.agentId) : '',
)
const ready = ref(false)
const memberLimitReached = computed(() =>
  orgStore.usageLimits.some((row) => row.name === 'members' && (row.used ?? 0) >= row.limit),
)
let keyNumber = 0
function pairingKey(agent: OrganizationAgent): AgentPairingResponse {
  keyNumber++
  return {
    agent: { ...agent },
    pairing_key: 'pair_5f2a91c7e04b4d6c8a13f07b' + keyNumber.toString().padStart(8, '0'),
  }
}
function findAgent(organizationId: string, agentId: string): OrganizationAgent {
  const agent = agents.find(
    (agent) => agent.id === agentId && agent.organization_id === organizationId,
  )
  if (!agent) throw new Error('Agent not found')
  return agent
}
const memory: AgentMemory = {
  bucket: 'acme-ml-store',
  schedule: props.scene.profile === 'retired' ? null : 'daily',
  pending: false,
  error: null,
  checkpoints: [18.4, 18.1, 17.6].map((size, index) => ({
    id: `checkpoint-${index}`,
    size: size * 1000000,
    harness: 'Claude Code',
    possibly_incompatible: false,
    taken_at: new Date(2026, 10, 9 - index, 3).toISOString(),
  })),
  ...props.scene.memory,
}
const roles = new Map(
  agents.map((agent) => [
    agent.id,
    props.scene.role ?? (agent.status === 'not_paired' ? '' : role),
  ]),
)
const toast = useToast()
const showToast = toast.add
const agentMemberships = new Map<string, AgentOrbit[]>()
for (const agent of agents) {
  if (agent.name === 'Orbie' && agent.status !== 'retired' && props.scene.profile !== 'new') {
    agentMemberships.set(
      agent.id,
      details.orbits.slice(0, 2).map((orbit, index) => ({
        id: orbit.id,
        name: orbit.name,
        added_at: `2026-11-0${index + 2}T12:00:00Z`,
      })),
    )
  } else if (props.scene.profile && agent.level === 'orbit' && agent.owner_id && agent.owner_name) {
    agentMemberships.set(agent.id, [
      { id: agent.owner_id, name: agent.owner_name, added_at: '2026-11-02T12:00:00Z' },
    ])
  }
}
const mocks = [
  ...orbitStoryMocks(details, agents, agentMemberships),
  spyOn(api, 'getOrganizationOrbits').mockResolvedValue(details.orbits),
  spyOn(api.agents, 'listOrbits').mockImplementation(async (_, id) => [
    ...(agentMemberships.get(id) ?? []),
  ]),
  spyOn(api.agents, 'addToOrbit').mockImplementation(async (_, id, orbitId) => {
    const orbit = orbitStore.orbitsList.find((item) => item.id === orbitId)
    if (!orbit) throw new Error('Orbit not found')
    const memberships = agentMemberships.get(id) ?? []
    if (!memberships.some((item) => item.id === orbitId)) {
      agentMemberships.set(id, [
        ...memberships,
        { id: orbit.id, name: orbit.name, added_at: '2026-11-12T12:00:00Z' },
      ])
    }
  }),
  spyOn(api.agents, 'removeFromOrbit').mockImplementation(async (_, id, orbitId) => {
    agentMemberships.set(
      id,
      (agentMemberships.get(id) ?? []).filter((item) => item.id !== orbitId),
    )
  }),
  spyOn(toast, 'add').mockImplementation((message) =>
    showToast(message.group === 'agent-role' ? { ...message, life: undefined } : message),
  ),
  spyOn(api.agents, 'getMemory').mockImplementation(async () => ({ ...memory })),
  spyOn(api.agents, 'setBackup').mockImplementation(async (_, __, schedule) => {
    memory.schedule = schedule
  }),
  spyOn(api.agents, 'retryBackup').mockImplementation(async () => {
    memory.error = null
    memory.pending = true
  }),
  spyOn(api.agents, 'restoreCheckpoint').mockImplementation(async () => {
    memory.pending = true
  }),
  spyOn(api.agents, 'getRole').mockImplementation(
    async (org, id) => roles.get(findAgent(org, id).id) ?? '',
  ),
  spyOn(api, 'getOrganizations').mockResolvedValue([organization]),
  spyOn(api, 'getOrganization').mockResolvedValue(details),
  spyOn(api, 'updateOrganization').mockImplementation(async (_, payload) => ({
    ...orgStore.organizationDetails!,
    name: payload.name,
  })),
  spyOn(api, 'updateOrganizationMember').mockImplementation(async (_, id, payload) => ({
    ...orgStore.organizationDetails!.members.find((member) => member.id === id)!,
    ...payload,
  })),
  spyOn(api, 'deleteMemberFormOrganization').mockResolvedValue({ detail: 'Member removed' }),
  spyOn(api, 'createInvite').mockImplementation(async (_, payload) => ({
    ...payload,
    id: payload.email,
    organization_id: organization.id,
    organization,
    invited_by_user: details.members[0]!.user,
    created_at: organization.created_at,
  })),
  spyOn(api, 'cancelInvitation').mockResolvedValue(undefined),
  spyOn(api.bucketSecrets, 'getBucketSecretsList').mockResolvedValue(
    props.scene.noBucket ? [] : [bucket],
  ),
  spyOn(api.bucketSecrets, 'getBucketSecret').mockResolvedValue(bucket),
  spyOn(api.agents, 'list').mockImplementation(async () => {
    const limit = orgStore.organizationDetails?.usage_limits.find((row) => row.name === 'agents')
    if (limit) limit.used = agents.filter((agent) => agent.status !== 'retired').length
    return agents.map((agent) => ({ ...agent }))
  }),
  spyOn(api.agents, 'get').mockImplementation(async (org, id) => ({ ...findAgent(org, id) })),
  spyOn(api.agents, 'create').mockImplementation(async (_, { orbit_id, user_id, ...payload }) => {
    const owner =
      details.orbits.find((orbit) => orbit.id === orbit_id)?.name ??
      details.members.find((member) => member.user.id === user_id)?.user.full_name
    const agent: OrganizationAgent = {
      ...newAgent,
      ...payload,
      owner_id: orbit_id ?? user_id ?? null,
      owner_name: owner ?? null,
      id: `new-agent-${keyNumber + 1}`,
    }
    agents.push(agent)
    return pairingKey(agent)
  }),
  spyOn(api.agents, 'regenerateKey').mockImplementation(async (org, id) =>
    pairingKey(findAgent(org, id)),
  ),
  spyOn(api.agents, 'update').mockImplementation(async (org, id, updates) => {
    const agent = findAgent(org, id)
    const { role, ...identity } = updates
    if (role !== undefined) roles.set(id, role)
    Object.assign(agent, identity)
    return { ...agent }
  }),
  spyOn(api.agents, 'updateClient').mockImplementation(async (org, id, version) => {
    const agent = findAgent(org, id)
    if (agent.client_update?.version !== version)
      throw new Error('This update is no longer available')
    agent.client_update = { ...agent.client_update, status: 'updating', reason: null }
    return { ...agent }
  }),
  spyOn(api.agents, 'rePair').mockImplementation(async (org, id) => {
    const agent = findAgent(org, id)
    agent.status = 'not_paired'
    agent.paired_at = null
    agent.last_seen_at = null
    return pairingKey(agent)
  }),
  spyOn(api.agents, 'retire').mockImplementation(async (org, id) => {
    const agent = findAgent(org, id)
    agent.status = 'retired'
    agentMemberships.delete(id)
    return { ...agent }
  }),
  spyOn(api.agents, 'delete').mockImplementation(async (org, id) => {
    agents.splice(agents.indexOf(findAgent(org, id)), 1)
  }),
  spyOn(GitHubService, 'getStarsCount').mockResolvedValue(1000),
]
orgStore.availableOrganizations = [organization]
orgStore.setCurrentOrganizationId(organization.id)
orgStore.organizationDetails = details
orbitStore.orbitsList = [...details.orbits]
orbitStore.currentOrbitId = props.scene.noBucket ? null : orbit.id

const emptyView = { render: () => null }
if (!router.hasRoute('organization'))
  router.addRoute({ name: 'organization', path: '/organization/:id', component: emptyView })
if (!router.hasRoute('organization-members'))
  router.addRoute('organization', { name: 'organization-members', path: '', component: emptyView })
if (!router.hasRoute('agent-profile'))
  router.addRoute({
    name: 'agent-profile',
    path: '/organization/:organizationId/agent/:agentId',
    component: emptyView,
    meta: { sidebarRoute: 'organization' },
  })
const routes = [
  ...SIDEBAR_SECTIONS.flatMap((section) => section.items.map((item) => item.route)),
  'setup',
  'organization-orbits',
  'organization-buckets',
  'organization-relays',
]
for (const name of routes) {
  if (!router.hasRoute(name))
    router.addRoute({ name, path: `/preview/${name}/:organizationId?/:id?`, component: emptyView })
}
const initialRoute = props.scene.profile
  ? { name: 'agent-profile', params: { organizationId: organization.id, agentId: agents[0]!.id } }
  : {
      name: props.scene.orbits ? 'organization-orbits' : 'organization-members',
      params: { id: organization.id },
    }
void router.replace(initialRoute).then(() => {
  ready.value = true
})
onBeforeUnmount(() => {
  for (const mock of mocks) mock.mockRestore()
})
</script>

<style scoped>
.members-page {
  padding-top: 30px;
}
.limits {
  margin: 24px 0 44px;
}
.members {
  margin-top: 24px;
}
.narrow {
  width: min(720px, 100%);
  padding: 16px;
}
</style>
