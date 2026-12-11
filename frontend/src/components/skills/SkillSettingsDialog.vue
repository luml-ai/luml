<template>
  <UiDialogRight
    :visible="true"
    :icon="Bolt"
    title="Skill settings"
    :footer-actions="footerActions"
    @update:visible="emit('close')"
  >
    <form id="skill-settings-form" class="form" @submit.prevent="save">
      <div class="field">
        <label for="skill-settings-name" class="label">Name</label>
        <InputText id="skill-settings-name" :model-value="skill.name" fluid disabled />
      </div>
      <div class="field">
        <label for="skill-settings-description" class="label">Description</label>
        <Textarea
          id="skill-settings-description"
          :model-value="skill.description ?? ''"
          class="textarea"
          fluid
          disabled
        />
        <small v-if="skill.latest_version != null" class="hint">
          From SKILL.md of v{{ skill.latest_version }}, the latest version.
        </small>
      </div>
      <div class="field">
        <label for="skill-settings-stages" class="label">Stages</label>
        <UiTagsSelect
          id="skill-settings-stages"
          v-model="stageNames"
          name="stages"
          :items="['Production', 'Pre-Production', 'Staging']"
          placeholder="Type to add stages"
          :disabled-values="lockedStages"
          :items-tooltips="lockedTooltips"
        />
      </div>
      <div class="field">
        <label for="skill-settings-agents" class="label">Agents</label>
        <AgentsSelect
          v-model="selectedIds"
          input-id="skill-settings-agents"
          :agents="agentOptions"
        />
      </div>
      <SkillWarning
        v-if="removed.length"
        :title="`${listNames(removed)} ${removed.length === 1 ? 'has' : 'have'} ${skill.name}.`"
        :description="`Once saved, ${removed.length === 1 ? removed[0] : 'they'} ${removed.length === 1 ? 'loses' : 'lose'} it.`"
      />
      <div v-if="selectedAgents.length" class="field">
        <span class="label">Versions</span>
        <div v-for="agent in selectedAgents" :key="agent.id" class="version-row">
          <AgentName :agent="agent" class="version-name" />
          <SkillVersionSelect
            :model-value="choices[agent.id] ?? null"
            :versions="versions"
            :stages="skill.stages"
            :fallback="fallbacks[agent.id]"
            :aria-label="`Version for ${agent.name}`"
            class="version-select"
            @update:model-value="choices[agent.id] = $event"
          />
        </div>
      </div>
    </form>
  </UiDialogRight>
</template>

<script setup lang="ts">
import { computed, reactive, ref, watch } from 'vue'
import { Bolt } from '@lucide/vue'
import { InputText, Textarea, useConfirm, useToast } from 'primevue'
import UiDialogRight, { type FooterActions } from '@/components/ui/dialogs/UiDialogRight.vue'
import UiTagsSelect from '@/components/ui/UiTagsSelect.vue'
import AgentName from '@/components/agents/AgentName.vue'
import { api } from '@/lib/api'
import type { OrganizationAgent } from '@/lib/api/agents/interfaces'
import type { Skill, SkillVersion, SkillUpdateIn } from '@/lib/api/organization-skills/interfaces'
import {
  agentChoice,
  choicePayload,
  defaultChoice,
  deleteSkillText,
  listNames,
  takesSkills,
  type ChoiceKey,
} from '@/lib/skills/skill-versions'
import { simpleErrorToast, simpleSuccessToast } from '@/lib/primevue/data/toasts'
import { getErrorMessage } from '@/helpers/helpers'
import AgentsSelect from './AgentsSelect.vue'
import SkillVersionSelect from './SkillVersionSelect.vue'
import SkillWarning from './SkillWarning.vue'

const props = defineProps<{
  organizationId: string
  skill: Skill
  versions: SkillVersion[]
  /** The organization's agents. */
  agents: OrganizationAgent[]
}>()
const emit = defineEmits<{ close: []; saved: [skill: Skill]; deleted: [] }>()

const confirm = useConfirm()
const toast = useToast()
const saving = ref(false)
const deleting = ref(false)
const stageNames = ref(props.skill.stages.map((stage) => stage.name))
const assignedIds = props.skill.agents.map((agent) => agent.agent_id)
const selectedIds = ref<string[]>([...assignedIds])
const choices = reactive<Record<string, ChoiceKey | null>>(
  Object.fromEntries(props.skill.agents.map((agent) => [agent.agent_id, agentChoice(agent)])),
)
const fallbacks = Object.fromEntries(
  props.skill.agents.map((agent) => [
    agent.agent_id,
    { follows: agent.stage_name, version: agent.version },
  ]),
)

// Retired agents are never listed; an agent that has the skill stays listed even if it no
// longer declares skills, so saving does not take the skill from it unasked.
const agentOptions = computed(() =>
  props.agents.filter((agent) => takesSkills(agent) || assignedIds.includes(agent.id)),
)
const selectedAgents = computed(() =>
  agentOptions.value.filter((agent) => selectedIds.value.includes(agent.id)),
)
const removed = computed(() =>
  props.skill.agents
    .filter((agent) => !selectedIds.value.includes(agent.agent_id))
    .map((agent) => agent.name),
)
const lockedStages = computed(() =>
  props.skill.stages.filter((stage) => stage.is_used).map((stage) => stage.name),
)
const lockedTooltips = computed(() =>
  Object.fromEntries(lockedStages.value.map((name) => [name, 'This stage is on a version.'])),
)

watch(selectedIds, (ids) => {
  for (const id of ids) {
    if (!(id in choices)) choices[id] = defaultChoice(props.versions, props.skill.stages)
  }
})

const footerActions = computed<FooterActions>(() => ({
  leftButton: {
    props: {
      label: 'Delete skill',
      severity: 'warn',
      variant: 'outlined',
      loading: deleting.value,
      disabled: saving.value,
      onClick: confirmDelete,
    },
  },
  rightButton: {
    props: {
      label: 'Save changes',
      type: 'submit',
      form: 'skill-settings-form',
      loading: saving.value,
      disabled: deleting.value,
    },
  },
}))

function stagesPayload(): Pick<SkillUpdateIn, 'stages' | 'expected_stage_ids'> {
  const current = props.skill.stages
  const changed =
    stageNames.value.length !== current.length ||
    stageNames.value.some((name, index) => name !== current[index]?.name)
  if (!changed) return {}
  return {
    stages: stageNames.value.map((name) => {
      const existing = current.find((stage) => stage.name === name)
      return existing ? { id: existing.id, name } : { name }
    }),
    expected_stage_ids: current.map((stage) => stage.id),
  }
}

async function save(): Promise<void> {
  if (saving.value) return
  saving.value = true
  try {
    const skill = await api.organizationSkills.update(props.organizationId, props.skill.id, {
      ...stagesPayload(),
      agents: selectedIds.value.map((id) => {
        const choice = choices[id]
        return choice ? { agent_id: id, ...choicePayload(choice) } : { agent_id: id }
      }),
    })
    toast.add(simpleSuccessToast(`${skill.name} saved`))
    emit('saved', skill)
  } catch (error) {
    toast.add(simpleErrorToast(getErrorMessage(error, 'Could not save the skill')))
  } finally {
    saving.value = false
  }
}

function confirmDelete(): void {
  const text = deleteSkillText(props.skill)
  confirm.require({
    ...text,
    rejectProps: { label: 'Cancel' },
    acceptProps: { label: 'Delete', severity: 'warn', outlined: true },
    accept: remove,
  })
}

async function remove(): Promise<void> {
  deleting.value = true
  try {
    await api.organizationSkills.delete({ organizationId: props.organizationId }, props.skill.id)
    toast.add(simpleSuccessToast(`${props.skill.name} deleted`))
    emit('deleted')
  } catch (error) {
    toast.add(simpleErrorToast(getErrorMessage(error, 'Could not delete the skill')))
  } finally {
    deleting.value = false
  }
}
</script>

<style scoped>
.form {
  display: flex;
  flex-direction: column;
  gap: 12px;
}
.field {
  display: flex;
  flex-direction: column;
  gap: 7px;
}
.label {
  align-self: flex-start;
}
.textarea {
  height: 72px;
  resize: none;
}
.hint {
  font-size: 12px;
  color: var(--p-text-muted-color);
}
.version-row {
  display: flex;
  align-items: center;
  justify-content: space-between;
  gap: 12px;
}
.version-name {
  min-width: 0;
}
.version-select {
  flex: 0 0 216px;
  width: 216px;
}
</style>
