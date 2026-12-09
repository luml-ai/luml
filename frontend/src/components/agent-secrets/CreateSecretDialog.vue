<template>
  <Dialog
    :visible="true"
    header="Create a new secret"
    modal
    :draggable="false"
    :closable="!saving"
    :pt="dialogPt"
    @update:visible="emit('close')"
  >
    <form class="form" @submit.prevent="create">
      <SecretFields
        v-model:name="name"
        v-model:value="value"
        v-model:tags="tags"
        v-model:agent-ids="agentIds"
        id-prefix="secret-create"
        :agents="owner ? undefined : agentOptions"
        :known-tags="knownTags"
      />
      <Button
        type="submit"
        label="Create"
        class="submit"
        fluid
        rounded
        :loading="saving"
        :disabled="!canCreate || saving"
      />
    </form>
  </Dialog>
</template>

<script setup lang="ts">
import { computed, ref } from 'vue'
import { Button, Dialog, useToast, type DialogPassThroughOptions } from 'primevue'
import { api } from '@/lib/api'
import type { OrganizationAgent } from '@/lib/api/agents/interfaces'
import type { OrganizationSecret, OwnSecret } from '@/lib/api/agent-secrets/interfaces'
import { secretNameError, takesSecrets } from '@/lib/agent-secrets/secrets'
import { simpleErrorToast, simpleSuccessToast } from '@/lib/primevue/data/toasts'
import { getErrorMessage } from '@/helpers/helpers'
import SecretFields from './SecretFields.vue'

const props = defineProps<{
  organizationId: string
  /** Create an own secret of this agent; without it, a secret of the organization. */
  owner?: OrganizationAgent
  /** The organization's agents, for a secret of the organization. */
  agents?: OrganizationAgent[]
  knownTags?: string[]
}>()
const emit = defineEmits<{ close: []; created: [secret: OrganizationSecret | OwnSecret] }>()

const dialogPt: DialogPassThroughOptions = {
  root: { style: 'width: min(500px, calc(100vw - 32px))' },
  header: { style: 'padding: 28px; text-transform: uppercase' },
  content: { style: 'padding: 0 28px 28px' },
}

const toast = useToast()
const name = ref('')
const value = ref('')
const tags = ref<string[]>([])
const agentIds = ref<string[]>([])
const saving = ref(false)

const agentOptions = computed(() => (props.agents ?? []).filter(takesSecrets))
const canCreate = computed(() => !!name.value && !!value.value && !secretNameError(name.value))

async function create(): Promise<void> {
  if (!canCreate.value || saving.value) return
  saving.value = true
  const payload = { name: name.value, value: value.value, tags: tags.value }
  try {
    const secret = props.owner
      ? await api.agentSecrets.createOwn(props.organizationId, props.owner.id, payload)
      : await api.agentSecrets.create(props.organizationId, {
          ...payload,
          agent_ids: agentIds.value,
        })
    toast.add(simpleSuccessToast(`${secret.name} created`))
    emit('created', secret)
  } catch (error) {
    toast.add(simpleErrorToast(getErrorMessage(error, 'Could not create the secret')))
  } finally {
    saving.value = false
  }
}
</script>

<style scoped>
.form {
  display: flex;
  flex-direction: column;
  gap: 12px;
}
.submit {
  margin-top: 16px;
}
</style>
