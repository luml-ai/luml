<template>
  <div v-if="scene.narrow" class="narrow"><OrganizationMembers /></div>
  <MembersPreviewShell v-else-if="ready" :owner="details.members[0]!.user">
    <OrganizationMembers>
      <template v-if="memberLimitReached" #invite-member>
        <Button disabled>Invite member <Plus :size="14" /></Button>
      </template>
    </OrganizationMembers>
  </MembersPreviewShell>
</template>

<script setup lang="ts">
import { computed, onBeforeUnmount, ref } from 'vue'
import { useRouter } from 'vue-router'
import { spyOn } from 'storybook/test'
import { Button } from 'primevue'
import { Plus } from '@lucide/vue'
import { SIDEBAR_SECTIONS } from '@/constants/constants'
import OrganizationMembers from '@/components/organizations/OrganizationMembers.vue'
import { useOrganizationStore } from '@/stores/organization'
import { useOrbitsStore } from '@/stores/orbits'
import { api } from '@/lib/api'
import { GitHubService } from '@/lib/github/GitHubService'
import { sceneData, type MembersScene } from './fixtures'
import MembersPreviewShell from './MembersPreviewShell.vue'

const props = defineProps<{ scene: MembersScene }>()
const { organization, details, bucket, orbit, newAgent, agents } = sceneData(props.scene)
const orgStore = useOrganizationStore()
const orbitStore = useOrbitsStore()
const router = useRouter()
const ready = ref(false)
const memberLimitReached = computed(() =>
  orgStore.usageLimits.some((row) => row.name === 'members' && row.used >= row.limit),
)
const key = 'pair_5f2a94d04db746c8886b8ebd16006b0a7be2d94a60'
const mocks = [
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
  spyOn(api.agents, 'list').mockImplementation(async () => [...agents]),
  spyOn(api.agents, 'create').mockImplementation(async (_, payload) => {
    const agent = { ...newAgent, ...payload }
    agents.push(agent)
    return { agent, pairing_key: key }
  }),
  spyOn(api.agents, 'regenerateKey').mockResolvedValue({ agent: newAgent, pairing_key: key }),
  spyOn(GitHubService, 'getStarsCount').mockResolvedValue(1000),
]
orgStore.availableOrganizations = [organization]
orgStore.setCurrentOrganizationId(organization.id)
orgStore.organizationDetails = details
orbitStore.orbitsList = details.orbits
orbitStore.currentOrbitId = props.scene.noBucket ? null : orbit.id

if (!props.scene.narrow) {
  const routes = [
    ...SIDEBAR_SECTIONS.flatMap((section) => section.items.map((item) => item.route)),
    'setup',
    'organization-members',
    'organization-orbits',
    'organization-buckets',
    'organization-relays',
  ]
  for (const route of routes) {
    if (!router.hasRoute(route))
      router.addRoute({
        name: route,
        path: `/preview/${route}/:organizationId?/:id?`,
        component: { render: () => null },
      })
  }
  void router
    .replace({ name: 'organization-members', params: { id: organization.id } })
    .then(() => {
      ready.value = true
    })
}
onBeforeUnmount(() => {
  for (const mock of mocks) mock.mockRestore()
})
</script>

<style scoped>
.narrow {
  width: min(720px, 100%);
  padding: 16px;
}
</style>
