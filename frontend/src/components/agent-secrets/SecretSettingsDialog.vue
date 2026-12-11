<template>
  <UiDialogRight
    :visible="true"
    :icon="Bolt"
    title="Secret settings"
    :footer-actions="footerActions"
    @update:visible="emit('close')"
  >
    <form id="secret-settings-form" class="form" @submit.prevent="save">
      <SecretFields
        v-model:name="name"
        v-model:value="value"
        v-model:tags="tags"
        v-model:agent-ids="selectedIds"
        id-prefix="secret-settings"
        saved
        :agents="organizationSecret ? agentOptions : undefined"
        :known-tags="knownTags"
      />
      <SkillWarning v-if="warning" v-bind="warning" />
    </form>
  </UiDialogRight>
</template>

<script setup lang="ts">
import { computed, ref } from 'vue'
import { Bolt } from '@lucide/vue'
import { useConfirm, useToast } from 'primevue'
import UiDialogRight, { type FooterActions } from '@/components/ui/dialogs/UiDialogRight.vue'
import SkillWarning from '@/components/skills/SkillWarning.vue'
import { api } from '@/lib/api'
import type { OrganizationAgent } from '@/lib/api/agents/interfaces'
import type {
  OrganizationSecret,
  OrganizationSecretUpdateIn,
  OwnSecret,
} from '@/lib/api/agent-secrets/interfaces'
import {
  deleteSecretText,
  removedAgentsWarning,
  secretNameError,
  takesSecrets,
} from '@/lib/agent-secrets/secrets'
import { simpleErrorToast, simpleSuccessToast } from '@/lib/primevue/data/toasts'
import { getErrorMessage } from '@/helpers/helpers'
import SecretFields from './SecretFields.vue'

const props = defineProps<{
  organizationId: string
  secret: OrganizationSecret | OwnSecret
  /** The agent of an own secret; without it, the secret belongs to the organization. */
  owner?: OrganizationAgent
  /** The organization's agents, for a secret of the organization. */
  agents?: OrganizationAgent[]
  knownTags?: string[]
}>()
const emit = defineEmits<{
  close: []
  saved: [secret: OrganizationSecret | OwnSecret]
  deleted: []
}>()

const confirm = useConfirm()
const toast = useToast()
const organizationSecret = !props.owner && 'agents' in props.secret ? props.secret : null
// Retired agents keep the secret whatever is saved, so they are not listed.
const assigned = (organizationSecret?.agents ?? []).filter((agent) => !agent.retired)
const assignedIds = assigned.map((agent) => agent.agent_id)

const name = ref(props.secret.name)
const value = ref('')
const tags = ref([...props.secret.tags])
const selectedIds = ref([...assignedIds])
const saving = ref(false)
const deleting = ref(false)

// An agent that has the secret stays listed even if it no longer declares secrets, so saving
// does not take the secret from it unasked.
const agentOptions = computed(() =>
  (props.agents ?? []).filter((agent) => takesSecrets(agent) || assignedIds.includes(agent.id)),
)
const warning = computed(() =>
  removedAgentsWarning(
    assigned
      .filter((agent) => !selectedIds.value.includes(agent.agent_id))
      .map((agent) => agent.name),
    props.secret.name,
  ),
)
const canSave = computed(() => !!name.value && !secretNameError(name.value))

const footerActions = computed<FooterActions>(() => ({
  leftButton: organizationSecret
    ? {
        props: {
          label: 'Delete secret',
          severity: 'warn',
          variant: 'outlined',
          loading: deleting.value,
          disabled: saving.value,
          onClick: confirmDelete,
        },
      }
    : undefined,
  rightButton: {
    props: {
      label: 'Save changes',
      type: 'submit',
      form: 'secret-settings-form',
      loading: saving.value,
      disabled: !canSave.value || deleting.value,
    },
  },
}))

function changes(): OrganizationSecretUpdateIn {
  const payload: OrganizationSecretUpdateIn = {}
  if (name.value !== props.secret.name) payload.name = name.value
  if (value.value) payload.value = value.value
  if (tags.value.join('\n') !== props.secret.tags.join('\n')) payload.tags = tags.value
  const agentsChanged =
    selectedIds.value.length !== assignedIds.length ||
    selectedIds.value.some((id) => !assignedIds.includes(id))
  if (organizationSecret && agentsChanged) payload.agent_ids = selectedIds.value
  return payload
}

async function save(): Promise<void> {
  if (!canSave.value || saving.value) return
  saving.value = true
  try {
    const secret = props.owner
      ? await api.agentSecrets.updateOwn(
          props.organizationId,
          props.owner.id,
          props.secret.id,
          changes(),
        )
      : await api.agentSecrets.update(props.organizationId, props.secret.id, changes())
    toast.add(simpleSuccessToast(`${secret.name} saved`))
    emit('saved', secret)
  } catch (error) {
    toast.add(simpleErrorToast(getErrorMessage(error, 'Could not save the secret')))
  } finally {
    saving.value = false
  }
}

function confirmDelete(): void {
  if (!organizationSecret) return
  confirm.require({
    ...deleteSecretText(organizationSecret),
    rejectProps: { label: 'Cancel' },
    acceptProps: { label: 'Delete', severity: 'warn', outlined: true },
    accept: remove,
  })
}

async function remove(): Promise<void> {
  deleting.value = true
  try {
    await api.agentSecrets.delete(props.organizationId, props.secret.id)
    toast.add(simpleSuccessToast(`${props.secret.name} deleted`))
    emit('deleted')
  } catch (error) {
    toast.add(simpleErrorToast(getErrorMessage(error, 'Could not delete the secret')))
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
</style>
