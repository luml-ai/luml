<template>
  <p v-if="!declared" class="muted">The client of {{ agent.name }} does not support secrets.</p>
  <div v-else-if="loadError" role="alert">
    {{ loadError }}
    <LuiButton label="Retry" variant="text" @click="load" />
  </div>
  <UiPageLoader v-else-if="given === null || own === null" />
  <template v-else>
    <AgentSecretsBlock
      title="Organization secrets"
      :rows="given"
      date-label="Added"
      :empty-text="active ? 'No secrets yet.' : 'No secrets.'"
      :note="!organizationAdmin && active ? 'Set by organization admins' : undefined"
      :add-label="organizationAdmin && active ? 'Add secret' : undefined"
      :actions-width="35"
      @add="adding = 'organization'"
    >
      <!-- Taking a secret away is allowed on a retired agent too. -->
      <template #actions="{ row }">
        <LuiButton
          v-if="organizationAdmin"
          v-tooltip.top="`Remove from ${agent.name}`"
          severity="secondary"
          variant="text"
          :aria-label="`Remove ${row.name} from ${agent.name}`"
          @click="confirmTake(row)"
        >
          <template #icon><X :size="14" /></template>
        </LuiButton>
      </template>
    </AgentSecretsBlock>
    <AgentSecretsBlock
      title="Own secrets"
      :rows="own"
      date-label="Created"
      :empty-text="active ? 'No own secrets yet.' : 'No own secrets.'"
      :note="namesOnly ? namesOnlyNote(own, agent) : undefined"
      :add-label="ownManageable && active ? 'Create secret' : undefined"
      :actions-width="70"
      @add="adding = 'own'"
    >
      <template #actions="{ row }">
        <template v-if="ownManageable">
          <LuiButton
            v-if="active"
            v-tooltip.top="'Secret settings'"
            severity="secondary"
            variant="text"
            :aria-label="`Settings of ${row.name}`"
            @click="editing = row"
          >
            <template #icon><Bolt :size="14" /></template>
          </LuiButton>
          <!-- Deleting is allowed on a retired agent too. -->
          <LuiButton
            v-tooltip.top="'Delete secret'"
            severity="secondary"
            variant="text"
            :aria-label="`Delete ${row.name}`"
            @click="confirmDelete(row)"
          >
            <template #icon><Trash2 :size="14" /></template>
          </LuiButton>
        </template>
      </template>
    </AgentSecretsBlock>
  </template>
  <AssignSecretsDialog
    v-if="adding === 'organization'"
    :agent="agent"
    :given="given?.map((secret) => secret.secret_id) ?? []"
    @close="adding = null"
    @added="onChanged"
  />
  <CreateSecretDialog
    v-if="adding === 'own'"
    :organization-id="agent.organization_id"
    :owner="agent"
    :known-tags="ownTags"
    @close="adding = null"
    @created="onChanged"
  />
  <SecretSettingsDialog
    v-if="editing"
    :organization-id="agent.organization_id"
    :secret="editing"
    :owner="agent"
    :known-tags="ownTags"
    @close="editing = null"
    @saved="onChanged"
  />
</template>

<script setup lang="ts">
import { computed, onMounted, ref } from 'vue'
import { LuiButton, useConfirm, useToast } from '@luml/lui'
import { Bolt, Trash2, X } from '@lucide/vue'
import { api } from '@/lib/api'
import type { OrganizationAgent } from '@/lib/api/agents/interfaces'
import type { GivenSecret, OwnSecret } from '@/lib/api/agent-secrets/interfaces'
import { namesOnlyNote } from '@/lib/agent-secrets/secrets'
import { simpleErrorToast, simpleSuccessToast } from '@/constants/toasts'
import { getErrorMessage } from '@/helpers/helpers'
import UiPageLoader from '@/components/ui/UiPageLoader.vue'
import CreateSecretDialog from '@/components/agent-secrets/CreateSecretDialog.vue'
import SecretSettingsDialog from '@/components/agent-secrets/SecretSettingsDialog.vue'
import AgentSecretsBlock from './AgentSecretsBlock.vue'
import AssignSecretsDialog from './AssignSecretsDialog.vue'

type GivenRow = GivenSecret & { id: string }

const props = defineProps<{
  agent: OrganizationAgent
  /** May give and take away the organization's secrets. */
  organizationAdmin: boolean
}>()

const confirm = useConfirm()
const toast = useToast()
const given = ref<GivenRow[] | null>(null)
const own = ref<OwnSecret[] | null>(null)
const loadError = ref('')
const adding = ref<'organization' | 'own' | null>(null)
const editing = ref<OwnSecret | null>(null)
const declared = computed(() => props.agent.capabilities.secrets?.version === 1)
const active = computed(() => props.agent.status === 'online' || props.agent.status === 'offline')
const ownManageable = computed(() => props.agent.permissions.includes('own_secrets'))
// An organization admin reads the names of what the user of a personal agent added.
const namesOnly = computed(() => !ownManageable.value && props.agent.level === 'personal')
const ownTags = computed(() => [...new Set((own.value ?? []).flatMap((secret) => secret.tags))])

async function load(): Promise<void> {
  if (!declared.value) return
  const { organization_id, id } = props.agent
  try {
    const [givenList, ownList] = await Promise.all([
      api.agentSecrets.listGiven(organization_id, id),
      api.agentSecrets.listOwn(organization_id, id),
    ])
    given.value = givenList.map((secret) => ({ ...secret, id: secret.secret_id }))
    own.value = ownList
    loadError.value = ''
  } catch (error) {
    loadError.value = getErrorMessage(error, 'Could not load secrets')
  }
}

async function onChanged(): Promise<void> {
  adding.value = null
  editing.value = null
  await load()
}

function confirmTake(secret: GivenRow): void {
  confirm.require({
    header: `Remove ${secret.name} from ${props.agent.name}?`,
    message: `${props.agent.name} no longer gets ${secret.name}.`,
    rejectProps: { label: 'Cancel' },
    acceptProps: { label: 'Remove', severity: 'warn', outlined: true },
    accept: async () => {
      try {
        await api.agentSecrets.take(props.agent.organization_id, props.agent.id, secret.secret_id)
      } catch (error) {
        toast.add(simpleErrorToast(getErrorMessage(error, 'Could not remove the secret')))
      }
      await load()
    },
  })
}

function confirmDelete(secret: OwnSecret): void {
  confirm.require({
    header: `Delete ${secret.name}?`,
    message: `It is deleted from ${props.agent.name} and cannot be undone.`,
    rejectProps: { label: 'Cancel' },
    acceptProps: { label: 'Delete', severity: 'warn', outlined: true },
    accept: async () => {
      try {
        await api.agentSecrets.deleteOwn(props.agent.organization_id, props.agent.id, secret.id)
        toast.add(simpleSuccessToast(`${secret.name} deleted`))
      } catch (error) {
        toast.add(simpleErrorToast(getErrorMessage(error, 'Could not delete the secret')))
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
