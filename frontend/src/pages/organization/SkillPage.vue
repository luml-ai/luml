<template>
  <UiPageLoader v-if="loading" />
  <p v-else-if="error" role="alert" class="view">{{ error }}</p>
  <div v-else-if="skill" class="view">
    <LuiBreadcrumb :items="breadcrumbs" style="padding-left: 0">
      <template #item="{ item }">
        <RouterLink v-if="item.route" :to="item.route">
          {{ item.label }}
        </RouterLink>
        <span v-else aria-current="page">{{ item.label }}</span>
      </template>
    </LuiBreadcrumb>
    <div class="header">
      <h1 class="title">{{ skill.name }}</h1>
      <LuiButton v-if="canEdit" label="Add version" class="add-version" @click="adding = true">
        <template #icon><Plus :size="14" /></template>
      </LuiButton>
    </div>
    <div class="content">
      <div class="toolbar">
        <div class="counter">{{ selected.length }} Selected</div>
        <template v-if="canEdit">
          <LuiButton
            v-tooltip="'Delete'"
            variant="text"
            severity="secondary"
            aria-label="Delete"
            :disabled="!selected.length"
            @click="requestDelete(scope, skill, selected)"
          >
            <template #icon><Trash2 :size="14" /></template>
          </LuiButton>
          <LuiButton
            v-tooltip="'Settings'"
            variant="text"
            severity="secondary"
            aria-label="Settings"
            :disabled="selected.length !== 1"
            @click="editing = selected[0] ?? null"
          >
            <template #icon><Bolt :size="14" /></template>
          </LuiButton>
        </template>
      </div>
      <div class="versions">
        <table aria-label="Skill versions">
          <thead>
            <tr>
              <th scope="col">
                <LuiCheckbox
                  aria-label="Select all versions"
                  :disabled="!versions.length"
                  :model-value="allSelected"
                  @update:model-value="toggleAll"
                />
              </th>
              <th scope="col">Artifact ID</th>
              <th
                v-for="column in columns"
                :key="column.key"
                scope="col"
                :aria-sort="sort?.key === column.key ? sort.direction : undefined"
              >
                <button class="sort" type="button" @click="toggleSort(column.key)">
                  {{ column.label }}
                  <component
                    :is="
                      sort?.key !== column.key
                        ? ArrowUpDown
                        : sort.direction === 'ascending'
                          ? ArrowUp
                          : ArrowDown
                    "
                    :size="14"
                  />
                </button>
              </th>
              <th scope="col">Used by</th>
            </tr>
          </thead>
          <tbody>
            <tr v-if="!versions.length">
              <td colspan="7" class="placeholder">No versions yet.</td>
            </tr>
            <tr
              v-for="data in sortedVersions"
              :key="data.id"
              :aria-selected="selectedIds.includes(data.id)"
              @click="toggleVersion(data.id)"
            >
              <td @click.stop>
                <LuiCheckbox
                  v-model="selectedIds"
                  :value="data.id"
                  :aria-label="'Select version ' + data.version"
                />
              </td>
              <td>
                <RouterLink :to="versionRoute(data)" class="id" @click.stop>{{
                  data.artifact.id
                }}</RouterLink>
              </td>
              <td>
                <div class="description-wrapper">
                  <div v-tooltip.top="data.artifact.description" class="description">
                    {{ data.artifact.description }}
                  </div>
                </div>
              </td>
              <td>
                <LuiTag v-if="data.stage_name" :severity="getStageTagSeverity(data.stage_name)">
                  {{ data.stage_name }}
                </LuiTag>
              </td>
              <td>v{{ data.version }}</td>
              <td>{{ new Date(data.created_at).toLocaleString() }}</td>
              <td>
                <div v-if="data.used_by.length" class="used-by" @click.stop>
                  <AgentList
                    :agents="data.used_by.map((agent) => listedAgent(agent, agents))"
                    :link-to="profileLink"
                    :width="230"
                  />
                  <small v-for="line in followerLines(data)" :key="line" class="via">{{
                    line
                  }}</small>
                </div>
              </td>
            </tr>
          </tbody>
        </table>
      </div>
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
import { LuiBreadcrumb, LuiButton, LuiCheckbox, LuiTag, useToast } from '@luml/lui'
import { ArrowDown, ArrowUp, ArrowUpDown, Bolt, Plus, Trash2 } from '@lucide/vue'
import AgentList from '@/components/agents/AgentList.vue'
import AgentSkillVersionDialog from '@/components/agents/AgentSkillVersionDialog.vue'
import AddSkillDialog from '@/components/skills/AddSkillDialog.vue'
import SkillSettingsDialog from '@/components/skills/SkillSettingsDialog.vue'
import VersionSettingsDialog from '@/components/skills/VersionSettingsDialog.vue'
import UiPageLoader from '@/components/ui/UiPageLoader.vue'
import { getStageTagSeverity } from '@/components/tracks/tracks.const'
import { useOrganizationSkill } from '@/hooks/useOrganizationSkill'
import { useDeleteSkillVersions } from '@/hooks/useDeleteSkillVersions'
import { PermissionEnum } from '@/lib/api/api.interfaces'
import type { ListedAgent } from '@/lib/api/agents/interfaces'
import type { SkillVersion } from '@/lib/api/organization-skills/interfaces'
import { listedAgent, listNames } from '@/lib/skills/skill-versions'
import { ownSkillOf, skillPageLinks } from '@/lib/skills/skill-pages'
import { simpleSuccessToast } from '@/constants/toasts'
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
const selectedIds = ref<string[]>([])
const selected = computed(() =>
  versions.value.filter((version) => selectedIds.value.includes(version.id)),
)
const allSelected = computed(
  () => !!versions.value.length && selected.value.length === versions.value.length,
)
const columns = [
  { key: 'description', label: 'Description' },
  { key: 'stage_name', label: 'Stage' },
  { key: 'version', label: 'Version' },
  { key: 'created_at', label: 'Creation time' },
] as const
type SortKey = (typeof columns)[number]['key']
const sort = ref<{ key: SortKey; direction: 'ascending' | 'descending' }>()
const sortedVersions = computed(() => {
  if (!sort.value) return versions.value
  const { key, direction } = sort.value
  const order = direction === 'ascending' ? 1 : -1
  return [...versions.value].sort((a, b) => {
    if (key === 'version') return order * (a.version - b.version)
    if (key === 'created_at') return order * (Date.parse(a.created_at) - Date.parse(b.created_at))
    const left = key === 'description' ? a.artifact.description : a.stage_name
    const right = key === 'description' ? b.artifact.description : b.stage_name
    return order * (left ?? '').localeCompare(right ?? '')
  })
})

function toggleSort(key: SortKey): void {
  const descending = sort.value?.key === key && sort.value.direction === 'ascending'
  sort.value = { key, direction: descending ? 'descending' : 'ascending' }
}
function toggleVersion(id: string): void {
  selectedIds.value = selectedIds.value.includes(id)
    ? selectedIds.value.filter((value) => value !== id)
    : [...selectedIds.value, id]
}
function toggleAll(): void {
  selectedIds.value = allSelected.value ? [] : versions.value.map((version) => version.id)
}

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
    selectedIds.value = selectedIds.value.filter((id) => !ids.includes(id))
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
  { label: store.currentOrganization?.name ?? '', route: `/organization/${props.organizationId}` },
  { ...links.value.parent, label: links.value.parent.label ?? '' },
  { label: skill.value?.name ?? '', route: undefined },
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
  selectedIds.value = []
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
.versions {
  overflow-x: auto;
}
table {
  border-collapse: collapse;
  width: 100%;
  text-align: left;
}
th,
td {
  padding: 10px 12px;
  border-bottom: 1px solid var(--p-content-border-color);
}
th {
  font-weight: 500;
  white-space: nowrap;
}
.sort {
  display: inline-flex;
  align-items: center;
  gap: 6px;
  background: none;
  border: none;
  padding: 0;
  color: inherit;
  font: inherit;
  cursor: pointer;
}
tbody tr[aria-selected] {
  cursor: pointer;
}
tbody tr[aria-selected]:hover {
  background: var(--p-content-hover-background);
}
tbody tr[aria-selected='true'] {
  background: var(--p-highlight-background);
}
.description-wrapper {
  min-width: 180px;
  overflow-wrap: anywhere;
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
