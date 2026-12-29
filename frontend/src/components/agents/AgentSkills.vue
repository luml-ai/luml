<template>
  <p v-if="!declared" class="muted">The client of {{ agent.name }} does not support skills.</p>
  <div v-else-if="loadError" role="alert">
    {{ loadError }}
    <LuiButton label="Retry" variant="text" @click="load" />
  </div>
  <UiPageLoader v-else-if="skills === null || ownSkills === null" />
  <template v-else>
    <AgentSkillsBlock
      title="Organization skills"
      :skills="skills"
      :empty-text="active ? 'No skills yet.' : 'No skills.'"
      :note="!organizationAdmin && active ? 'Set by organization admins' : undefined"
      :can-add="manageable"
      :manageable="manageable"
      :remove-label="`Remove from ${agent.name}`"
      :remove-icon="X"
      :link-to="organizationLink"
      @add="adding = 'organization'"
      @edit="editing = { skill: $event, own: false }"
      @remove="confirmRemove"
    />
    <AgentSkillsBlock
      title="Own skills"
      :skills="ownSkills"
      :empty-text="active ? 'No own skills yet.' : 'No own skills.'"
      :can-add="ownManageable"
      :manageable="ownManageable"
      remove-label="Delete"
      :remove-icon="Trash2"
      :link-to="ownLink"
      @add="adding = 'own'"
      @edit="editing = { skill: $event, own: true }"
      @remove="confirmDelete"
    />
  </template>
  <AssignSkillsDialog
    v-if="adding === 'organization'"
    :agent="agent"
    :given="skills?.map((skill) => skill.skill_id) ?? []"
    @close="adding = null"
    @added="onChanged"
  />
  <AddSkillDialog
    v-if="adding === 'own'"
    :scope="{ organizationId: agent.organization_id, agentId: agent.id }"
    @close="adding = null"
    @added="onChanged"
  />
  <AgentSkillVersionDialog
    v-if="editing"
    :agent="agent"
    :agent-skill="editing.skill"
    :own="editing.own"
    @close="editing = null"
    @saved="onChanged"
  />
</template>

<script setup lang="ts">
import { computed, onMounted, ref } from 'vue'
import { LuiButton, useConfirm, useToast } from '@luml/lui'
import { Trash2, X } from '@lucide/vue'
import { api } from '@/lib/api'
import type { OrganizationAgent } from '@/lib/api/agents/interfaces'
import type { AgentSkill } from '@/lib/api/organization-skills/interfaces'
import { simpleErrorToast, simpleSuccessToast } from '@/constants/toasts'
import { skillPageLinks } from '@/lib/skills/skill-pages'
import { getErrorMessage } from '@/helpers/helpers'
import UiPageLoader from '@/components/ui/UiPageLoader.vue'
import AddSkillDialog from '@/components/skills/AddSkillDialog.vue'
import AgentSkillsBlock from './AgentSkillsBlock.vue'
import AssignSkillsDialog from './AssignSkillsDialog.vue'
import AgentSkillVersionDialog from './AgentSkillVersionDialog.vue'

const props = defineProps<{
  agent: OrganizationAgent
  /** May give, change and take away the organization's skills. */
  organizationAdmin: boolean
}>()

const confirm = useConfirm()
const toast = useToast()
const skills = ref<AgentSkill[] | null>(null)
const ownSkills = ref<AgentSkill[] | null>(null)
const loadError = ref('')
const adding = ref<'organization' | 'own' | null>(null)
const editing = ref<{ skill: AgentSkill; own: boolean } | null>(null)
const declared = computed(() => props.agent.capabilities.skills?.version === 1)
const active = computed(() => props.agent.status === 'online' || props.agent.status === 'offline')
const manageable = computed(() => props.organizationAdmin && active.value)
const ownManageable = computed(() => active.value && props.agent.permissions.includes('own_skills'))

function organizationLink(skill: AgentSkill) {
  if (!props.organizationAdmin || !skill.version_id) return null
  return skillPageLinks({ organizationId: props.agent.organization_id }, skill.skill_id).version(
    skill.version_id,
  )
}

function ownLink(skill: AgentSkill) {
  if (!skill.version_id) return null
  const scope = { organizationId: props.agent.organization_id, agentId: props.agent.id }
  return skillPageLinks(scope, skill.skill_id, props.agent).version(skill.version_id)
}

async function load(): Promise<void> {
  if (!declared.value) return
  const { organization_id, id } = props.agent
  try {
    const [given, own] = await Promise.all([
      api.organizationSkills.listAgentSkills(organization_id, id),
      api.organizationSkills.listOwnSkills(organization_id, id),
    ])
    skills.value = given
    ownSkills.value = own
    loadError.value = ''
  } catch (error) {
    loadError.value = getErrorMessage(error, 'Could not load skills')
  }
}

async function onChanged(): Promise<void> {
  adding.value = null
  editing.value = null
  await load()
}

function confirmRemove(skill: AgentSkill): void {
  confirm.require({
    header: `Remove ${skill.name} from ${props.agent.name}?`,
    message: `${props.agent.name} no longer gets ${skill.name}.`,
    rejectProps: { label: 'Cancel' },
    acceptProps: { label: 'Remove', severity: 'warn', outlined: true },
    accept: async () => {
      try {
        await api.organizationSkills.takeAgentSkill(
          props.agent.organization_id,
          props.agent.id,
          skill.skill_id,
        )
      } catch (error) {
        toast.add(simpleErrorToast(getErrorMessage(error, 'Could not remove the skill')))
      }
      await load()
    },
  })
}

function confirmDelete(skill: AgentSkill): void {
  confirm.require({
    header: `Delete ${skill.name}?`,
    message: `It is deleted from ${props.agent.name} with all its versions and cannot be undone.`,
    rejectProps: { label: 'Cancel' },
    acceptProps: { label: 'Delete', severity: 'warn', outlined: true },
    accept: async () => {
      try {
        await api.organizationSkills.delete(
          { organizationId: props.agent.organization_id, agentId: props.agent.id },
          skill.skill_id,
        )
        toast.add(simpleSuccessToast(`${skill.name} deleted`))
      } catch (error) {
        toast.add(simpleErrorToast(getErrorMessage(error, 'Could not delete the skill')))
      }
      await load()
    },
  })
}

onMounted(load)
</script>

<style scoped>
.muted {
  font-size: 14px;
  color: var(--p-text-muted-color);
}
</style>
