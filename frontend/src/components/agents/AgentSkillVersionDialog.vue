<template>
  <UiDialogRight
    :visible="true"
    :icon="Bolt"
    title="Skill version"
    :footer-actions="footerActions"
    @update:visible="emit('close')"
  >
    <form id="agent-skill-version-form" class="form" @submit.prevent="save">
      <div class="field">
        <label for="agent-skill-name" class="label">Skill</label>
        <InputText id="agent-skill-name" :model-value="agentSkill.name" fluid disabled />
      </div>
      <div class="field">
        <label for="agent-skill-version" class="label">Version</label>
        <SkillVersionSelect
          v-model="choice"
          input-id="agent-skill-version"
          :versions="versions"
          :stages="stages"
          :fallback="{ follows: agentSkill.stage_name, version: agentSkill.version }"
          :disabled="loading"
        />
      </div>
      <p v-if="error" role="alert">{{ error }}</p>
    </form>
  </UiDialogRight>
</template>

<script setup lang="ts">
import { computed, onMounted, ref } from 'vue'
import { Bolt } from '@lucide/vue'
import { InputText } from 'primevue'
import UiDialogRight, { type FooterActions } from '@/components/ui/dialogs/UiDialogRight.vue'
import SkillVersionSelect from '@/components/skills/SkillVersionSelect.vue'
import { api } from '@/lib/api'
import type { OrganizationAgent } from '@/lib/api/agents/interfaces'
import type { TrackStage } from '@/lib/api/orbit-tracks/interfaces'
import type { AgentSkill, SkillVersion } from '@/lib/api/organization-skills/interfaces'
import { agentChoice, choicePayload, type ChoiceKey } from '@/lib/skills/skill-versions'
import { getErrorMessage } from '@/helpers/helpers'

const props = defineProps<{
  agent: OrganizationAgent
  agentSkill: AgentSkill
  /** The skill is an own skill of the agent. */
  own?: boolean
}>()
const emit = defineEmits<{ close: []; saved: [] }>()

const versions = ref<SkillVersion[]>([])
const stages = ref<TrackStage[]>([])
const choice = ref<ChoiceKey | null>(agentChoice(props.agentSkill))
const loading = ref(true)
const saving = ref(false)
const error = ref('')

const footerActions = computed<FooterActions>(() => ({
  rightButton: {
    props: {
      label: 'Save changes',
      type: 'submit',
      form: 'agent-skill-version-form',
      loading: saving.value,
      disabled: loading.value || !choice.value,
    },
  },
}))

async function save(): Promise<void> {
  if (!choice.value || saving.value) return
  saving.value = true
  error.value = ''
  try {
    const args = [
      props.agent.organization_id,
      props.agent.id,
      props.agentSkill.skill_id,
      choicePayload(choice.value),
    ] as const
    if (props.own) await api.organizationSkills.changeOwnSkill(...args)
    else await api.organizationSkills.changeAgentSkill(...args)
    emit('saved')
  } catch (cause) {
    error.value = getErrorMessage(cause, 'Could not change the version')
  } finally {
    saving.value = false
  }
}

onMounted(async () => {
  const scope = {
    organizationId: props.agent.organization_id,
    agentId: props.own ? props.agent.id : undefined,
  }
  try {
    const [skill, loaded] = await Promise.all([
      api.organizationSkills.get(scope, props.agentSkill.skill_id),
      api.organizationSkills.listVersions(scope, props.agentSkill.skill_id),
    ])
    stages.value = skill.stages
    versions.value = loaded
  } catch (cause) {
    error.value = getErrorMessage(cause, 'Could not load the versions')
  } finally {
    loading.value = false
  }
})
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
  gap: 8px;
}
.label {
  font-weight: 500;
  align-self: flex-start;
}
</style>
