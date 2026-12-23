<template>
  <div v-if="loadError" role="alert">
    {{ loadError }}
    <Button label="Retry" text @click="load" />
  </div>
  <UiPageLoader v-else-if="skills === null || buckets === null" />
  <div v-else-if="bucketState !== 'chosen'" class="welcome">
    <Puzzle :size="35" color="var(--p-primary-color)" />
    <template v-if="bucketState === 'missing'">
      <h3 class="welcome-label">Choose a bucket for skills</h3>
      <div class="welcome-text">
        <p>The organization's skills are stored in one of its buckets.</p>
        <p>It can't be changed later.</p>
      </div>
      <form class="welcome-action" @submit.prevent="useBucket">
        <Select
          v-model="selectedBucket"
          class="welcome-select"
          aria-label="Bucket for skills"
          :options="buckets"
          option-label="bucket_name"
          option-value="id"
          placeholder="Select a bucket"
        />
        <Button
          type="submit"
          label="Use bucket"
          :loading="savingBucket"
          :disabled="!selectedBucket"
        />
      </form>
    </template>
    <template v-else>
      <h3 class="welcome-label">Connect a bucket first</h3>
      <div class="welcome-text">
        <p>The organization's skills are stored in one of its buckets.</p>
        <p>This organization has no bucket yet.</p>
      </div>
      <div class="welcome-action">
        <Button
          label="Go to Buckets"
          @click="router.push({ name: 'organization-buckets', params: { id: organizationId } })"
        />
      </div>
    </template>
  </div>
  <div v-else-if="!skills.length" class="welcome">
    <Puzzle :size="35" color="var(--p-primary-color)" />
    <h3 class="welcome-label">No skills yet</h3>
    <div class="welcome-action">
      <Button @click="adding = true">Add skill <Plus :size="14" /></Button>
    </div>
  </div>
  <div v-else>
    <div class="header">
      <h3 class="label">Skills ({{ skills.length }})</h3>
      <Button severity="secondary" @click="adding = true">
        <span>Add skill</span>
        <Plus :size="14" />
      </Button>
    </div>
    <div class="toolbar">
      <IconField>
        <InputText v-model="search" size="small" placeholder="Search" aria-label="Search skills" />
        <InputIcon><Search :size="12" /></InputIcon>
      </IconField>
    </div>
    <div v-if="!shownSkills.length" class="placeholder">No skills match the search.</div>
    <div v-else class="list">
      <SkillCard
        v-for="skill in shownSkills"
        :key="skill.id"
        :organization-id="organizationId"
        :skill="skill"
        :organization-agents="agents"
        @settings="openSettings(skill)"
      />
    </div>
  </div>
  <AddSkillDialog
    v-if="adding"
    :scope="{ organizationId }"
    @close="adding = false"
    @added="onAdded"
  />
  <SkillSettingsDialog
    v-if="settings"
    :organization-id="organizationId"
    :skill="settings.skill"
    :versions="settings.versions"
    :agents="agents"
    @close="settings = null"
    @saved="onSaved"
    @deleted="onDeleted"
  />
</template>

<script setup lang="ts">
import { computed, onMounted, ref } from 'vue'
import { useRouter } from 'vue-router'
import { Button, IconField, InputIcon, InputText, Select, useToast } from 'primevue'
import { Plus, Puzzle, Search } from '@lucide/vue'
import { api } from '@/lib/api'
import type { OrganizationAgent } from '@/lib/api/agents/interfaces'
import type { BucketSecret } from '@/lib/api/bucket-secrets/interfaces'
import type { Skill, SkillVersion } from '@/lib/api/organization-skills/interfaces'
import { useOrganizationStore } from '@/stores/organization'
import { simpleErrorToast, simpleSuccessToast } from '@/lib/primevue/data/toasts'
import { getErrorMessage } from '@/helpers/helpers'
import UiPageLoader from '@/components/ui/UiPageLoader.vue'
import AddSkillDialog from '@/components/skills/AddSkillDialog.vue'
import SkillCard from '@/components/skills/SkillCard.vue'
import SkillSettingsDialog from '@/components/skills/SkillSettingsDialog.vue'

const router = useRouter()
const toast = useToast()
const organizationStore = useOrganizationStore()
const organizationId = computed(() => organizationStore.currentOrganization?.id ?? '')
const skills = ref<Skill[] | null>(null)
const buckets = ref<BucketSecret[] | null>(null)
const agents = ref<OrganizationAgent[]>([])
const loadError = ref('')
const search = ref('')
const selectedBucket = ref<string | null>(null)
const savingBucket = ref(false)
const adding = ref(false)
const settings = ref<{ skill: Skill; versions: SkillVersion[] } | null>(null)

const bucketState = computed(() => {
  if (organizationStore.organizationDetails?.skills_bucket_secret_id) return 'chosen'
  return buckets.value?.length ? 'missing' : 'none'
})
const shownSkills = computed(() => {
  const query = search.value.trim().toLowerCase()
  if (!query || !skills.value) return skills.value ?? []
  return skills.value.filter(
    (skill) =>
      skill.name.toLowerCase().includes(query) || skill.description?.toLowerCase().includes(query),
  )
})

async function load(): Promise<void> {
  loadError.value = ''
  try {
    const [skillList, bucketList, agentList] = await Promise.all([
      api.organizationSkills.list(organizationId.value),
      api.bucketSecrets.getBucketSecretsList(organizationId.value),
      api.agents.list(organizationId.value),
    ])
    skills.value = skillList
    buckets.value = bucketList
    agents.value = agentList
  } catch (error) {
    loadError.value = getErrorMessage(error, 'Could not load skills')
  }
}

async function useBucket(): Promise<void> {
  if (!selectedBucket.value || savingBucket.value) return
  savingBucket.value = true
  try {
    await api.organizationSkills.setBucket(organizationId.value, selectedBucket.value)
    if (organizationStore.organizationDetails)
      organizationStore.organizationDetails.skills_bucket_secret_id = selectedBucket.value
  } catch (error) {
    toast.add(simpleErrorToast(getErrorMessage(error, 'Could not use the bucket')))
  } finally {
    savingBucket.value = false
  }
}

async function openSettings(skill: Skill): Promise<void> {
  try {
    const versions = await api.organizationSkills.listVersions(
      { organizationId: organizationId.value },
      skill.id,
    )
    settings.value = { skill, versions }
  } catch (error) {
    toast.add(simpleErrorToast(getErrorMessage(error, 'Could not load the skill')))
  }
}

async function refreshUsage(): Promise<void> {
  try {
    await organizationStore.getOrganizationDetails(organizationId.value, { background: true })
  } catch (error) {
    toast.add(simpleErrorToast(getErrorMessage(error, 'Could not refresh organization usage')))
  }
}

async function onAdded(): Promise<void> {
  adding.value = false
  toast.add(simpleSuccessToast('Skill added'))
  await Promise.all([load(), refreshUsage()])
}

function onSaved(skill: Skill): void {
  settings.value = null
  skills.value = (skills.value ?? []).map((item) => (item.id === skill.id ? skill : item))
}

async function onDeleted(): Promise<void> {
  const id = settings.value?.skill.id
  settings.value = null
  skills.value = (skills.value ?? []).filter((item) => item.id !== id)
  await refreshUsage()
}

onMounted(load)
</script>

<style scoped>
.header {
  display: flex;
  justify-content: space-between;
  align-items: center;
  margin-bottom: 12px;
}
.label {
  font-size: 20px;
  font-weight: 500;
}
.toolbar {
  margin-bottom: 16px;
}
:deep(.p-iconfield) {
  max-width: 237px;
}
:deep(.p-iconfield .p-inputicon:last-child) {
  inset-inline-end: 9px;
}
:deep(.p-iconfield .p-inputtext) {
  width: 100%;
}
.list {
  display: flex;
  flex-direction: column;
  gap: 24px;
}
.placeholder {
  color: var(--p-text-muted-color);
}
.welcome {
  display: flex;
  flex-direction: column;
  justify-content: center;
  align-items: center;
  text-align: center;
  gap: 8px;
  padding: 36px 20px;
  border-radius: 8px;
  box-shadow: var(--card-shadow);
  border: 1px solid var(--p-content-border-color);
  background-color: var(--p-card-background);
}
.welcome-label {
  font-weight: 500;
}
.welcome-text {
  font-size: 12px;
  color: var(--p-text-muted-color);
}
.welcome-action {
  margin-top: 16px;
  display: flex;
  align-items: stretch;
  gap: 12px;
  text-align: left;
}
.welcome-select {
  width: 280px;
}
</style>
