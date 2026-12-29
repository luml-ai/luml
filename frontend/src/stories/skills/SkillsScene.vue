<template>
  <OrganizationPreviewShell v-if="ready" :owner="details.members[0]!.user">
    <div v-if="route.name === 'organization-skills'" class="organization-page">
      <OrganizationInfo />
      <OrganizationLimits class="limits" :rows="orgStore.usageLimits" :pending-invites="0" />
      <OrganizationTabs />
      <div class="views"><OrganizationSkills /></div>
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
import type { BucketSecret } from '@/lib/api/bucket-secrets/interfaces'
import type {
  AgentSkill,
  Skill,
  SkillVersion,
  SkillVersionChoice,
} from '@/lib/api/organization-skills/interfaces'
import { ModelDownloader } from '@/lib/bucket-service'
import { GitHubService } from '@/lib/github/GitHubService'
import { useAuthStore } from '@/stores/auth'
import { useOrbitsStore } from '@/stores/orbits'
import { useOrganizationStore } from '@/stores/organization'
import OrganizationInfo from '@/components/organizations/OrganizationInfo.vue'
import OrganizationLimits from '@/components/organizations/OrganizationLimits.vue'
import OrganizationTabs from '@/components/organizations/OrganizationTabs.vue'
import OrganizationSkills from '@/components/organizations/OrganizationSkills.vue'
import SkillPage from '@/pages/organization/SkillPage.vue'
import SkillVersionPage from '@/pages/organization/SkillVersionPage.vue'
import SkillVersionOverview from '@/pages/organization/SkillVersionOverview.vue'
import SkillVersionFiles from '@/pages/organization/SkillVersionFiles.vue'
import AgentProfilePage from '@/pages/organization/AgentProfilePage.vue'
import { sceneData } from '../organization/fixtures'
import OrganizationPreviewShell from '../organization/OrganizationPreviewShell.vue'
import { skillMembers } from '../registry/fixtures'
import {
  ORGANIZATION_ID,
  PROFILE_ID,
  sceneAgents,
  sceneOwnSkills,
  sceneSkills,
  skillAgent,
  type SkillRecord,
  type SkillsScene,
} from './fixtures'

const props = defineProps<{ scene: SkillsScene }>()
const route = useRoute()
const router = useRouter()
const orgStore = useOrganizationStore()
const ready = ref(false)
const { organization, details, bucket, orbit } = sceneData({})
const all = [
  PermissionEnum.list,
  PermissionEnum.read,
  PermissionEnum.create,
  PermissionEnum.update,
  PermissionEnum.delete,
]
organization.permissions = props.scene.viewer
  ? { ...organization.permissions, agent: [PermissionEnum.list, PermissionEnum.read], skill: [] }
  : { ...organization.permissions, skill: all }
details.permissions = organization.permissions
details.skills_bucket_secret_id = props.scene.bucket ? null : bucket.id
const buckets: BucketSecret[] =
  props.scene.bucket === 'none'
    ? []
    : [bucket, { ...bucket, id: 'us-bucket', bucket_name: 'luml-artifacts-us' }]
const agents = sceneAgents(props.scene)
const records = sceneSkills(props.scene, agents)
const ownRecords = sceneOwnSkills()
const encoder = new TextEncoder()

function record(id: string): SkillRecord {
  const found = [...records, ...ownRecords].find((item) => item.skill.id === id)
  if (!found) throw new Error('Skill not found')
  return found
}

function skillOf(item: SkillRecord): Skill {
  const uploaded = item.versions.map((version) => version.version)
  return {
    ...item.skill,
    stages: item.skill.stages.map((stage) => ({
      ...stage,
      is_used: item.versions.some((version) => version.stage_id === stage.id),
    })),
    total_versions: item.versions.length,
    latest_version: uploaded.length ? Math.max(...uploaded) : null,
    agents: item.agents
      .flatMap((assignment) => skillAgent(item, assignment, agents) ?? [])
      .sort((a, b) => a.name.localeCompare(b.name)),
  }
}

function versionOf(item: SkillRecord, version: SkillRecord['versions'][number]): SkillVersion {
  return {
    ...version,
    used_by: skillOf(item).agents.filter((agent) => agent.version_id === version.id),
  }
}

function agentSkills(agentId: string, from = records): AgentSkill[] {
  return from.flatMap((item) => {
    const assignment = item.agents.find((entry) => entry.agentId === agentId)
    const agent = assignment && skillAgent(item, assignment, agents, true)
    if (!agent) return []
    return [
      {
        ...agent,
        skill_id: item.skill.id,
        name: item.skill.name,
        description: item.skill.description,
      },
    ]
  })
}

function choose(item: SkillRecord, agentId: string, choice: SkillVersionChoice): void {
  const stageId = choice.stage_id ?? null
  const versionId = stageId
    ? (item.versions.find((version) => version.stage_id === stageId)?.id ?? null)
    : (choice.version_id ?? null)
  const existing = item.agents.find((entry) => entry.agentId === agentId)
  if (existing) Object.assign(existing, { stageId, versionId })
  else item.agents.push({ agentId, stageId, versionId, added: new Date().toISOString() })
}

const skillsApi = api.organizationSkills
const mocks = [
  spyOn(skillsApi, 'list').mockImplementation(async () =>
    details.skills_bucket_secret_id ? records.map(skillOf) : [],
  ),
  spyOn(skillsApi, 'get').mockImplementation(async (_, id) => skillOf(record(id))),
  spyOn(skillsApi, 'listVersions').mockImplementation(async (_, id) => {
    const item = record(id)
    return item.versions.map((version) => versionOf(item, version))
  }),
  spyOn(skillsApi, 'getVersion').mockImplementation(async (_, id, versionId) => {
    const item = record(id)
    const version = item.versions.find((entry) => entry.id === versionId)
    if (!version) throw new Error('Version not found')
    return versionOf(item, version)
  }),
  spyOn(skillsApi, 'setBucket').mockImplementation(async (_, id) => {
    details.skills_bucket_secret_id = id
  }),
  spyOn(skillsApi, 'create').mockRejectedValue(new Error('Not in the preview')),
  spyOn(skillsApi, 'createVersion').mockRejectedValue(new Error('Not in the preview')),
  spyOn(skillsApi, 'update').mockImplementation(async (_, id, payload) => {
    const item = record(id)
    if (payload.agents) {
      const kept = item.agents.filter(
        (entry) =>
          agents.find((agent) => agent.id === entry.agentId)?.status === 'retired' ||
          payload.agents?.some((agent) => agent.agent_id === entry.agentId),
      )
      item.agents.splice(0, item.agents.length, ...kept)
      for (const agent of payload.agents) choose(item, agent.agent_id, agent)
    }
    return skillOf(item)
  }),
  spyOn(skillsApi, 'delete').mockImplementation(async (_, id) => {
    const list = records.includes(record(id)) ? records : ownRecords
    list.splice(list.indexOf(record(id)), 1)
  }),
  spyOn(skillsApi, 'deleteVersions').mockImplementation(async (_, id, versionIds) => {
    const item = record(id)
    item.versions = item.versions.filter((version) => !versionIds.includes(version.id))
  }),
  spyOn(skillsApi, 'updateVersion').mockImplementation(async (_, id, versionId, payload) => {
    const item = record(id)
    if ('stage_id' in payload) {
      for (const version of item.versions) {
        if (version.id === versionId) version.stage_id = payload.stage_id ?? null
        else if (version.stage_id === payload.stage_id) version.stage_id = null
        version.stage_name =
          item.skill.stages.find((stage) => stage.id === version.stage_id)?.name ?? null
      }
    }
    return versionOf(item, item.versions.find((version) => version.id === versionId)!)
  }),
  spyOn(skillsApi, 'getVersionDownloadUrl').mockResolvedValue({ url: 'https://bucket.test/skill' }),
  spyOn(skillsApi, 'listAgentSkills').mockImplementation(async (_, agentId) =>
    agentSkills(agentId),
  ),
  spyOn(skillsApi, 'giveAgentSkills').mockImplementation(async (_, agentId, given) => {
    for (const item of given) choose(record(item.skill_id), agentId, item)
    return agentSkills(agentId)
  }),
  spyOn(skillsApi, 'changeAgentSkill').mockImplementation(async (_, agentId, id, choice) => {
    choose(record(id), agentId, choice)
    return agentSkills(agentId).find((item) => item.skill_id === id)!
  }),
  spyOn(skillsApi, 'listOwnSkills').mockImplementation(async (_, agentId) =>
    agentSkills(agentId, ownRecords),
  ),
  spyOn(skillsApi, 'changeOwnSkill').mockImplementation(async (_, agentId, id, choice) => {
    choose(record(id), agentId, choice)
    return agentSkills(agentId, ownRecords).find((item) => item.skill_id === id)!
  }),
  spyOn(skillsApi, 'takeAgentSkill').mockImplementation(async (_, agentId, id) => {
    const item = record(id)
    item.agents = item.agents.filter((entry) => entry.agentId !== agentId)
  }),
  spyOn(ModelDownloader.prototype, 'getFileFromBucket').mockImplementation(
    async (_, fileName) => encoder.encode(skillMembers[fileName] ?? '').buffer as never,
  ),
  spyOn(api, 'getOrganizations').mockResolvedValue([organization]),
  spyOn(api, 'getOrganization').mockResolvedValue(details),
  spyOn(api.agents, 'list').mockImplementation(async () => agents.map((agent) => ({ ...agent }))),
  spyOn(api.agents, 'get').mockImplementation(async (_, id) => ({
    ...agents.find((agent) => agent.id === id)!,
  })),
  spyOn(api.bucketSecrets, 'getBucketSecretsList').mockResolvedValue(buckets),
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
    path: '/organization/:organizationId/skills/:skillId',
    name: 'organization-skill',
    component: SkillPage,
    props: true,
  },
  {
    path: '/organization/:organizationId/skills/:skillId/versions/:versionId',
    component: SkillVersionPage,
    props: true,
    children: [
      { path: '', name: 'organization-skill-version', component: SkillVersionOverview },
      { path: 'files', name: 'organization-skill-version-files', component: SkillVersionFiles },
    ],
  },
  {
    path: '/organization/:organizationId/agent/:agentId/skills/:skillId',
    name: 'agent-own-skill',
    component: SkillPage,
    props: true,
  },
  {
    path: '/organization/:organizationId/agent/:agentId/skills/:skillId/versions/:versionId',
    component: SkillVersionPage,
    props: true,
    children: [
      { path: '', name: 'agent-own-skill-version', component: SkillVersionOverview },
      { path: 'files', name: 'agent-own-skill-version-files', component: SkillVersionFiles },
    ],
  },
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
  skills: { name: 'organization-skills', params: { id: ORGANIZATION_ID } },
  skill: {
    name: 'organization-skill',
    params: { organizationId: ORGANIZATION_ID, skillId: 'feature-review' },
  },
  version: {
    name: 'organization-skill-version',
    params: { organizationId: ORGANIZATION_ID, skillId: 'feature-review', versionId: 'sv3' },
  },
  'version-files': {
    name: 'organization-skill-version-files',
    params: { organizationId: ORGANIZATION_ID, skillId: 'feature-review', versionId: 'sv3' },
  },
  profile: {
    name: 'agent-profile',
    params: { organizationId: ORGANIZATION_ID, agentId: PROFILE_ID },
  },
  'own-skill': {
    name: 'agent-own-skill',
    params: {
      organizationId: ORGANIZATION_ID,
      agentId: PROFILE_ID,
      skillId: 'churn-feature-notes',
    },
  },
  'own-version': {
    name: 'agent-own-skill-version-files',
    params: {
      organizationId: ORGANIZATION_ID,
      agentId: PROFILE_ID,
      skillId: 'churn-feature-notes',
      versionId: 'cn2',
    },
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
