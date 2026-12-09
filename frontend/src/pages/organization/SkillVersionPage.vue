<template>
  <UiPageLoader v-if="loading" />
  <p v-else-if="error" role="alert" class="page-content">{{ error }}</p>
  <p v-else-if="!version" role="alert" class="page-content">Version not found.</p>
  <div v-else-if="skill" class="page-content">
    <Breadcrumb :model="breadcrumbs" :pt="{ root: { style: 'padding-left: 0' } }">
      <template #item="{ item, props: itemProps }">
        <RouterLink v-if="item.route" :to="item.route" v-bind="itemProps.action">
          {{ item.label }}
        </RouterLink>
        <span v-else aria-current="page">{{ item.label }}</span>
      </template>
    </Breadcrumb>
    <div class="header">
      <div class="title">Artifact details</div>
      <div class="toolbar">
        <Button
          v-if="canEdit"
          v-tooltip="'Settings'"
          variant="text"
          severity="secondary"
          aria-label="Settings"
          @click="editing = true"
        >
          <template #icon><Bolt :size="16" /></template>
        </Button>
        <Button
          v-tooltip="'Download'"
          variant="text"
          severity="secondary"
          aria-label="Download"
          :loading="downloading"
          @click="download"
        >
          <template #icon><Download :size="16" /></template>
        </Button>
      </div>
    </div>
    <Tabs :value="String(route.name)">
      <TabList :pt="{ tabList: { style: 'border-width: 0 0 1px' } }">
        <Tab
          v-for="tab in tabs"
          :key="tab.routeName"
          :value="tab.routeName"
          class="tab"
          @click="router.push({ name: tab.routeName })"
        >
          <component :is="tab.icon" :size="14" />
          <span>{{ tab.label }}</span>
        </Tab>
      </TabList>
    </Tabs>
    <div class="view-wrapper">
      <RouterView v-slot="{ Component }">
        <component :is="Component" :version="version" :download-source="downloadSource" />
      </RouterView>
    </div>
    <VersionSettingsDialog
      v-if="editing"
      :scope="scope"
      :version="version"
      :versions="versions"
      :stages="skill.stages"
      :settings-title="agentId ? 'Skill version' : 'Skill settings'"
      @close="editing = false"
      @saved="onSaved"
      @delete="deleteVersion"
    />
    <AgentSkillVersionDialog
      v-if="skillSettings && owner && ownSkill"
      :agent="owner"
      :agent-skill="ownSkill"
      own
      @close="skillSettings = false"
      @saved="onSkillSaved"
    />
    <SkillSettingsDialog
      v-else-if="skillSettings && !agentId"
      :organization-id="organizationId"
      :skill="skill"
      :versions="versions"
      :agents="agents"
      @close="skillSettings = false"
      @saved="onSkillSaved"
      @deleted="router.replace({ name: 'organization-skills', params: { id: organizationId } })"
    />
  </div>
</template>

<script setup lang="ts">
import { computed, ref, toRef } from 'vue'
import { useRoute, useRouter } from 'vue-router'
import { Breadcrumb, Button, Tab, TabList, Tabs, useToast } from 'primevue'
import { Bolt, Download, Folder, LayoutDashboard } from '@lucide/vue'
import UiPageLoader from '@/components/ui/UiPageLoader.vue'
import AgentSkillVersionDialog from '@/components/agents/AgentSkillVersionDialog.vue'
import SkillSettingsDialog from '@/components/skills/SkillSettingsDialog.vue'
import VersionSettingsDialog from '@/components/skills/VersionSettingsDialog.vue'
import { useOrganizationSkill } from '@/hooks/useOrganizationSkill'
import { useDeleteSkillVersions } from '@/hooks/useDeleteSkillVersions'
import { api } from '@/lib/api'
import { PermissionEnum } from '@/lib/api/api.interfaces'
import { PresignedUrlCache } from '@/lib/bucket-service/presigned-url-cache'
import { ownSkillOf, skillPageLinks } from '@/lib/skills/skill-pages'
import { simpleErrorToast } from '@/lib/primevue/data/toasts'
import { downloadFileFromBlob, getErrorMessage } from '@/helpers/helpers'
import { useOrganizationStore } from '@/stores/organization'

const props = defineProps<{
  organizationId: string
  skillId: string
  versionId: string
  /** A version of an own skill of this agent. */
  agentId?: string
}>()
const route = useRoute()
const router = useRouter()
const toast = useToast()
const store = useOrganizationStore()
const { scope, owner, skill, versions, agents, loading, error, reload } = useOrganizationSkill(
  toRef(props, 'organizationId'),
  toRef(props, 'skillId'),
  toRef(props, 'agentId'),
)
const links = computed(() => skillPageLinks(scope.value, props.skillId, owner.value))
const ownSkill = computed(() => skill.value && owner.value && ownSkillOf(skill.value, owner.value))
const editing = ref(false)
const skillSettings = ref(false)
const downloading = ref(false)
const { requestDelete } = useDeleteSkillVersions({
  openSkillSettings: () => {
    editing.value = false
    skillSettings.value = true
  },
  settingsTitle: () => (props.agentId ? 'Skill version' : 'Skill settings'),
  deleted: () => {
    void router.replace(links.value.skill)
  },
})

const tabs = computed(() => [
  { label: 'Overview', routeName: links.value.overviewRoute, icon: LayoutDashboard },
  { label: 'Files', routeName: links.value.filesRoute, icon: Folder },
])
const version = computed(() => versions.value.find((item) => item.id === props.versionId))
const canEdit = computed(() => {
  if (store.readOnlyReason) return false
  if (props.agentId) return links.value.canEditOwn
  return !!store.currentOrganization?.permissions?.skill?.includes(PermissionEnum.update)
})
const breadcrumbs = computed(() => [
  { label: store.currentOrganization?.name, route: `/organization/${props.organizationId}` },
  links.value.parent,
  { label: skill.value?.name, route: router.resolve(links.value.skill).fullPath },
  { label: version.value ? `v${version.value.version}` : '' },
])

const urls = new PresignedUrlCache(async (versionId) => {
  const { url } = await api.organizationSkills.getVersionDownloadUrl(
    scope.value,
    props.skillId,
    versionId,
  )
  return url
})
const downloadSource = computed(() => urls.source(props.versionId))

async function download(): Promise<void> {
  if (!version.value || downloading.value) return
  downloading.value = true
  try {
    const blob = await downloadSource.value.withUrl(async (url) => {
      const response = await fetch(url)
      if (!response.ok) throw new Error('Could not download the artifact')
      return response.blob()
    })
    downloadFileFromBlob(blob, version.value.artifact.file_name)
  } catch (cause) {
    toast.add(simpleErrorToast(getErrorMessage(cause, 'Could not download the artifact')))
  } finally {
    downloading.value = false
  }
}

function deleteVersion(): void {
  if (skill.value && version.value) requestDelete(scope.value, skill.value, [version.value])
}

async function onSaved(): Promise<void> {
  editing.value = false
  await reload()
}

async function onSkillSaved(): Promise<void> {
  skillSettings.value = false
  await reload()
}
</script>

<style scoped>
.page-content {
  padding-top: 18px;
}
.header {
  display: flex;
}
.title {
  margin-bottom: 20px;
}
.toolbar {
  margin-left: auto;
}
.tab {
  border: none;
  display: flex;
  align-items: center;
  gap: 7px;
}
.view-wrapper {
  padding-top: 20px;
}
</style>
