<template>
  <UiPageLoader v-if="loading" />
  <p v-else-if="error" role="alert" class="view">{{ error }}</p>
  <div v-else-if="skill" class="view">
    <Breadcrumb :model="breadcrumbs" :pt="{ root: { style: 'padding-left: 0' } }">
      <template #item="{ item, props: itemProps }">
        <RouterLink v-if="item.route" :to="item.route" v-bind="itemProps.action">
          {{ item.label }}
        </RouterLink>
        <span v-else aria-current="page">{{ item.label }}</span>
      </template>
    </Breadcrumb>
    <div class="header">
      <h1 class="title">{{ skill.name }}</h1>
      <Button v-if="canEdit" label="Add version" class="add-version" @click="adding = true">
        <template #icon><Plus :size="14" /></template>
      </Button>
    </div>
    <div class="content">
      <div class="toolbar">
        <div class="counter">{{ selected.length }} Selected</div>
        <template v-if="canEdit">
          <Button
            v-tooltip="'Delete'"
            variant="text"
            severity="secondary"
            aria-label="Delete"
            :disabled="!selected.length"
            @click="requestDelete(scope, skill, selected)"
          >
            <template #icon><Trash2 :size="14" /></template>
          </Button>
          <Button
            v-tooltip="'Settings'"
            variant="text"
            severity="secondary"
            aria-label="Settings"
            :disabled="selected.length !== 1"
            @click="editing = selected[0] ?? null"
          >
            <template #icon><Bolt :size="14" /></template>
          </Button>
        </template>
      </div>
      <DataTable
        v-model:selection="selected"
        :value="versions"
        selection-mode="multiple"
        data-key="id"
        class="table-white"
        :pt="TABLE_PT"
        table-style="table-layout: fixed"
      >
        <template #empty><div class="placeholder">No versions yet.</div></template>
        <Column selection-mode="multiple" :pt="{ headerCell: { style: 'width: 60px' } }" />
        <Column header="Artifact ID" :pt="{ headerCell: { style: 'width: 180px' } }">
          <template #body="{ data }: { data: SkillVersion }">
            <RouterLink :to="versionRoute(data)" class="id">{{ data.artifact.id }}</RouterLink>
          </template>
        </Column>
        <Column field="artifact.description" header="Description" sortable>
          <template #body="{ data }: { data: SkillVersion }">
            <div class="description-wrapper">
              <div v-tooltip.top="data.artifact.description" class="description">
                {{ data.artifact.description }}
              </div>
            </div>
          </template>
        </Column>
        <Column
          field="stage_name"
          header="Stage"
          sortable
          :pt="{ headerCell: { style: 'width: 140px' } }"
        >
          <template #body="{ data }: { data: SkillVersion }">
            <Tag v-if="data.stage_name" :severity="getStageTagSeverity(data.stage_name)">
              {{ data.stage_name }}
            </Tag>
          </template>
        </Column>
        <Column
          field="version"
          header="Version"
          sortable
          :pt="{ headerCell: { style: 'width: 100px' } }"
        >
          <template #body="{ data }: { data: SkillVersion }">v{{ data.version }}</template>
        </Column>
        <Column
          field="created_at"
          header="Creation time"
          sortable
          :pt="{ headerCell: { style: 'width: 200px' } }"
        >
          <template #body="{ data }: { data: SkillVersion }">
            {{ new Date(data.created_at).toLocaleString() }}
          </template>
        </Column>
        <Column header="Used by" :pt="{ headerCell: { style: 'width: 250px' } }">
          <template #body="{ data }: { data: SkillVersion }">
            <div v-if="data.used_by.length" class="used-by">
              <AgentList
                :agents="data.used_by.map((agent) => listedAgent(agent, agents))"
                :link-to="profileLink"
                :width="230"
              />
              <small v-for="line in followerLines(data)" :key="line" class="via">{{ line }}</small>
            </div>
          </template>
        </Column>
      </DataTable>
    </div>
    <AddSkillDialog
      v-if="adding"
      :scope="scope"
      :skill-id="skill.id"
      @close="adding = false"
      @added="onAdded"
    />
    <VersionSettingsDialog
      v-if="editing"
      :scope="scope"
      :version="editing"
      :versions="versions"
      :stages="skill.stages"
      :settings-title="settingsTitle"
      @close="editing = null"
      @saved="onVersionSaved"
      @delete="deleteEdited"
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
import { useRouter } from 'vue-router'
import { Breadcrumb, Button, Column, DataTable, Tag, useToast } from 'primevue'
import { Bolt, Plus, Trash2 } from '@lucide/vue'
import AgentList from '@/components/agents/AgentList.vue'
import AgentSkillVersionDialog from '@/components/agents/AgentSkillVersionDialog.vue'
import AddSkillDialog from '@/components/skills/AddSkillDialog.vue'
import SkillSettingsDialog from '@/components/skills/SkillSettingsDialog.vue'
import VersionSettingsDialog from '@/components/skills/VersionSettingsDialog.vue'
import UiPageLoader from '@/components/ui/UiPageLoader.vue'
import { getStageTagSeverity, TABLE_PT } from '@/components/tracks/tracks.const'
import { useOrganizationSkill } from '@/hooks/useOrganizationSkill'
import { useDeleteSkillVersions } from '@/hooks/useDeleteSkillVersions'
import { PermissionEnum } from '@/lib/api/api.interfaces'
import type { ListedAgent } from '@/lib/api/agents/interfaces'
import type { SkillVersion } from '@/lib/api/organization-skills/interfaces'
import { listedAgent, listNames } from '@/lib/skills/skill-versions'
import { ownSkillOf, skillPageLinks } from '@/lib/skills/skill-pages'
import { simpleSuccessToast } from '@/lib/primevue/data/toasts'
import { useOrganizationStore } from '@/stores/organization'

const props = defineProps<{
  organizationId: string
  skillId: string
  /** The page of an own skill of this agent. */
  agentId?: string
}>()
const router = useRouter()
const toast = useToast()
const store = useOrganizationStore()
const { scope, owner, skill, versions, agents, loading, error, reload } = useOrganizationSkill(
  toRef(props, 'organizationId'),
  toRef(props, 'skillId'),
  toRef(props, 'agentId'),
)
const selected = ref<SkillVersion[]>([])
const adding = ref(false)
const editing = ref<SkillVersion | null>(null)
const skillSettings = ref(false)
const { requestDelete } = useDeleteSkillVersions({
  openSkillSettings: () => {
    editing.value = null
    skillSettings.value = true
  },
  settingsTitle: () => settingsTitle.value,
  deleted: async (ids) => {
    editing.value = null
    selected.value = selected.value.filter((version) => !ids.includes(version.id))
    await reload()
  },
})

const links = computed(() => skillPageLinks(scope.value, props.skillId, owner.value))
const settingsTitle = computed(() => (props.agentId ? 'Skill version' : 'Skill settings'))
const ownSkill = computed(() => skill.value && owner.value && ownSkillOf(skill.value, owner.value))
const canEdit = computed(() => {
  if (store.readOnlyReason) return false
  if (props.agentId) return links.value.canEditOwn
  return !!store.currentOrganization?.permissions?.skill?.includes(PermissionEnum.update)
})
const breadcrumbs = computed(() => [
  { label: store.currentOrganization?.name, route: `/organization/${props.organizationId}` },
  links.value.parent,
  { label: skill.value?.name },
])

function versionRoute(version: SkillVersion) {
  return links.value.version(version.id)
}

function profileLink(agent: ListedAgent): string {
  return `/organization/${props.organizationId}/agent/${agent.id}`
}

/** "Codie via Staging": the agents that get this version by following a stage. */
function followerLines(version: SkillVersion): string[] {
  const byStage = new Map<string, string[]>()
  for (const agent of version.used_by) {
    if (!agent.stage_name) continue
    byStage.set(agent.stage_name, [...(byStage.get(agent.stage_name) ?? []), agent.name])
  }
  return [...byStage].map(([stage, names]) => `${listNames(names)} via ${stage}`)
}

function deleteEdited(): void {
  if (skill.value && editing.value) requestDelete(scope.value, skill.value, [editing.value])
}

async function onAdded(): Promise<void> {
  adding.value = false
  toast.add(simpleSuccessToast('Version added'))
  await reload()
}

async function onVersionSaved(): Promise<void> {
  editing.value = null
  selected.value = []
  await reload()
}

async function onSkillSaved(): Promise<void> {
  skillSettings.value = false
  await reload()
}
</script>

<style scoped>
.view {
  padding-top: 18px;
}
.header {
  display: flex;
  justify-content: space-between;
  align-items: center;
  margin-bottom: 20px;
}
.title {
  white-space: nowrap;
  flex: 1 1 auto;
  overflow: hidden;
  text-overflow: ellipsis;
}
.add-version {
  flex: 0 0 auto;
}
.content {
  padding: 12px;
  border: 1px solid var(--p-content-border-color);
  border-radius: 8px;
  background-color: var(--p-card-background);
  overflow: hidden;
}
@media (min-width: 768px) {
  .content {
    margin: 0 -88px;
  }
}
.toolbar {
  display: flex;
  align-items: center;
  gap: 12px;
  margin-bottom: 10px;
  font-weight: 500;
}
.counter {
  font-variant-numeric: tabular-nums;
}
.id {
  width: 148px;
  overflow: hidden;
  white-space: nowrap;
  text-overflow: ellipsis;
  color: var(--p-text-link-color);
  text-decoration: underline;
  display: inline-block;
}
.description-wrapper {
  height: 34px;
  display: flex;
  align-items: center;
}
.description {
  overflow: hidden;
  text-overflow: ellipsis;
  display: -webkit-box;
  -webkit-line-clamp: 2;
  -webkit-box-orient: vertical;
  line-clamp: 2;
}
.used-by {
  display: flex;
  flex-direction: column;
  gap: 2px;
}
.via {
  font-size: 12px;
  color: var(--p-text-muted-color);
}
.placeholder {
  color: var(--p-text-muted-color);
}
</style>
