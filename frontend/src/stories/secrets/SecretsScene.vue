<template>
  <OrganizationPreviewShell v-if="ready" :owner="details.members[0]!.user">
    <div v-if="route.name === 'organization-secrets'" class="organization-page">
      <OrganizationInfo />
      <OrganizationLimits class="limits" :rows="orgStore.usageLimits" :pending-invites="0" />
      <OrganizationTabs />
      <div class="views"><OrganizationSecrets /></div>
    </div>
    <RouterView v-else />
  </OrganizationPreviewShell>
  <LuiConfirmDialog style="width: 21.75rem" />
</template>

<script setup lang="ts">
import { onBeforeUnmount, ref } from 'vue'
import { useRoute, useRouter, type RouteRecordRaw } from 'vue-router'
import { spyOn } from 'storybook/test'
import { LuiConfirmDialog } from '@luml/lui'
import { SIDEBAR_SECTIONS } from '@/constants/constants'
import { api } from '@/lib/api'
import { PermissionEnum } from '@/lib/api/api.interfaces'
import type { OwnSecret } from '@/lib/api/agent-secrets/interfaces'
import { GitHubService } from '@/lib/github/GitHubService'
import { useAuthStore } from '@/stores/auth'
import { useOrbitsStore } from '@/stores/orbits'
import { useOrganizationStore } from '@/stores/organization'
import OrganizationInfo from '@/components/organizations/OrganizationInfo.vue'
import OrganizationLimits from '@/components/organizations/OrganizationLimits.vue'
import OrganizationTabs from '@/components/organizations/OrganizationTabs.vue'
import OrganizationSecrets from '@/components/organizations/OrganizationSecrets.vue'
import AgentProfilePage from '@/pages/organization/AgentProfilePage.vue'
import { sceneData } from '../organization/fixtures'
import OrganizationPreviewShell from '../organization/OrganizationPreviewShell.vue'
import { ORGANIZATION_ID, PROFILE_ID } from '../skills/fixtures'
import {
  givenSecrets,
  organizationSecret,
  sceneOwnSecrets,
  sceneSecrets,
  secretSceneAgents,
  type SecretRecord,
  type SecretsScene,
} from './fixtures'

const props = defineProps<{ scene: SecretsScene }>()
const route = useRoute()
const router = useRouter()
const orgStore = useOrganizationStore()
const ready = ref(false)
const { organization, details, orbit } = sceneData({})
const all = [
  PermissionEnum.list,
  PermissionEnum.read,
  PermissionEnum.create,
  PermissionEnum.update,
  PermissionEnum.delete,
]
organization.permissions = props.scene.viewer
  ? {
      ...organization.permissions,
      agent: [PermissionEnum.list, PermissionEnum.read],
      skill: [],
      agent_secret: [],
    }
  : { ...organization.permissions, skill: all, agent_secret: all }
details.permissions = organization.permissions
const agents = secretSceneAgents(props.scene)
const records = sceneSecrets(props.scene, agents)
const own = sceneOwnSecrets()
const now = () => new Date().toISOString()

function record(id: string): SecretRecord {
  const found = records.find((item) => item.secret.id === id)
  if (!found) throw new Error('Secret not found')
  return found
}

function ownSecret(id: string): OwnSecret {
  const found = own.find((item) => item.id === id)
  if (!found) throw new Error('Secret not found')
  return found
}

const secretsApi = api.agentSecrets
const mocks = [
  spyOn(secretsApi, 'list').mockImplementation(async () =>
    records.map((item) => organizationSecret(item, agents)),
  ),
  spyOn(secretsApi, 'get').mockImplementation(async (_, id) =>
    organizationSecret(record(id), agents),
  ),
  spyOn(secretsApi, 'create').mockImplementation(async (_, payload) => {
    const item: SecretRecord = {
      secret: {
        id: `secret-${records.length + 1}`,
        name: payload.name,
        tags: payload.tags,
        created_at: now(),
        updated_at: now(),
      },
      agents: payload.agent_ids.map((agentId) => ({ agentId, added: now() })),
    }
    records.push(item)
    return organizationSecret(item, agents)
  }),
  spyOn(secretsApi, 'update').mockImplementation(async (_, id, payload) => {
    const item = record(id)
    if (payload.name) item.secret.name = payload.name
    if (payload.tags) item.secret.tags = payload.tags
    if (payload.agent_ids) {
      const ids = payload.agent_ids
      const kept = item.agents.filter(
        (entry) =>
          ids.includes(entry.agentId) ||
          agents.find((agent) => agent.id === entry.agentId)?.status === 'retired',
      )
      const added = ids
        .filter((agentId) => !kept.some((entry) => entry.agentId === agentId))
        .map((agentId) => ({ agentId, added: now() }))
      item.agents = [...kept, ...added]
    }
    item.secret.updated_at = now()
    return organizationSecret(item, agents)
  }),
  spyOn(secretsApi, 'delete').mockImplementation(async (_, id) => {
    records.splice(records.indexOf(record(id)), 1)
  }),
  spyOn(secretsApi, 'listGiven').mockImplementation(async (_, agentId) =>
    givenSecrets(records, agentId),
  ),
  spyOn(secretsApi, 'give').mockImplementation(async (_, agentId, ids) => {
    for (const id of ids) record(id).agents.push({ agentId, added: now() })
    return givenSecrets(records, agentId)
  }),
  spyOn(secretsApi, 'take').mockImplementation(async (_, agentId, id) => {
    const item = record(id)
    item.agents = item.agents.filter((entry) => entry.agentId !== agentId)
  }),
  spyOn(secretsApi, 'listOwn').mockImplementation(async () => own.map((item) => ({ ...item }))),
  spyOn(secretsApi, 'createOwn').mockImplementation(async (_, __, payload) => {
    const item: OwnSecret = {
      id: `own-${own.length + 1}`,
      name: payload.name,
      tags: payload.tags,
      created_by: details.members[0]!.user.full_name,
      created_at: now(),
      updated_at: now(),
    }
    own.push(item)
    return item
  }),
  spyOn(secretsApi, 'updateOwn').mockImplementation(async (_, __, id, payload) => {
    const item = ownSecret(id)
    if (payload.name) item.name = payload.name
    if (payload.tags) item.tags = payload.tags
    item.updated_at = now()
    return { ...item }
  }),
  spyOn(secretsApi, 'deleteOwn').mockImplementation(async (_, __, id) => {
    own.splice(own.indexOf(ownSecret(id)), 1)
  }),
  spyOn(api, 'getOrganizations').mockResolvedValue([organization]),
  spyOn(api, 'getOrganization').mockResolvedValue(details),
  spyOn(api.agents, 'list').mockImplementation(async () => agents.map((agent) => ({ ...agent }))),
  spyOn(api.agents, 'get').mockImplementation(async (_, id) => ({
    ...agents.find((agent) => agent.id === id)!,
  })),
  spyOn(GitHubService, 'getStarsCount').mockResolvedValue(1000),
]

useAuthStore().isAuth = true
orgStore.availableOrganizations = [organization]
orgStore.setCurrentOrganizationId(organization.id)
orgStore.organizationDetails = details
const orbitStore = useOrbitsStore()
orbitStore.orbitsList = [orbit]
orbitStore.currentOrbitId = orbit.id

const emptyView = { render: () => null }
const routes: RouteRecordRaw[] = [
  {
    path: '/organization/:organizationId/agent/:agentId',
    name: 'agent-profile',
    component: AgentProfilePage,
    props: true,
  },
]
for (const item of routes) {
  if (item.name && router.hasRoute(item.name)) router.removeRoute(item.name)
  router.addRoute(item)
}
for (const name of [
  'organization-members',
  'organization-orbits',
  'organization-buckets',
  'organization-relays',
  'organization-skills',
  'organization-secrets',
]) {
  if (!router.hasRoute(name))
    router.addRoute('organization', {
      name,
      path: name.replace('organization-', ''),
      component: emptyView,
    })
}
for (const name of [
  ...SIDEBAR_SECTIONS.flatMap((section) => section.items.map((item) => item.route)),
  'setup',
]) {
  if (!router.hasRoute(name))
    router.addRoute({ name, path: `/preview/${name}/:organizationId?/:id?`, component: emptyView })
}

const pages = {
  secrets: { name: 'organization-secrets', params: { id: ORGANIZATION_ID } },
  profile: {
    name: 'agent-profile',
    params: { organizationId: ORGANIZATION_ID, agentId: PROFILE_ID },
  },
}
void router.replace(pages[props.scene.page]).then(() => {
  ready.value = true
})

onBeforeUnmount(() => {
  for (const mock of mocks) mock.mockRestore()
})
</script>

<style scoped>
.organization-page {
  padding-top: 30px;
}
.limits {
  margin: 24px 0 44px;
}
.views {
  padding-top: 24px;
}
</style>
