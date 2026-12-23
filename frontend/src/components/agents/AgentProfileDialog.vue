<template>
  <AddAgentDialog
    v-if="action === 'edit'"
    :key="agent.id"
    :agent="agent"
    :saving="saving"
    @save="submit"
    @close="emit('close')"
  />
  <PairAgentDialog
    v-else-if="action === 're-pair' || action === 'continue-pairing'"
    :key="`${agent.id}-${action}`"
    :agent="agent"
    :header="action === 're-pair' ? `Re-pair ${agent.name}` : 'Pair agent'"
    :initial-key="action === 're-pair' ? (pairingKey ?? null) : null"
    @close="emit('close')"
  />
  <Dialog
    v-else-if="confirmation"
    :visible="true"
    modal
    :draggable="false"
    :header="confirmation.header ?? `${confirmation.accept} ${agent.name}?`"
    :style="{ width: 'min(348px, calc(100vw - 32px))' }"
    :closable="!saving"
    :close-on-escape="!saving"
    @update:visible="emit('close')"
  >
    <p>{{ confirmation.message }}</p>
    <template #footer>
      <Button label="Cancel" :disabled="saving" @click="emit('close')" />
      <Button
        :label="confirmation.accept"
        severity="warn"
        outlined
        :disabled="saving"
        :loading="saving"
        @click="submit()"
      />
    </template>
  </Dialog>
</template>

<script lang="ts">
export type AgentProfileAction =
  | 'edit'
  | 're-pair-confirm'
  | 're-pair'
  | 'continue-pairing'
  | 'update-client'
  | 'retire'
  | 'delete'
</script>

<script setup lang="ts">
import { computed, ref } from 'vue'
import { Button, Dialog, useToast } from 'primevue'
import AddAgentDialog from '@/components/organizations/AddAgentDialog.vue'
import PairAgentDialog from '@/components/organizations/PairAgentDialog.vue'
import { getErrorMessage } from '@/helpers/helpers'
import { api } from '@/lib/api'
import type { AgentPairingResponse, UpdateAgentPayload } from '@/lib/api/agents'
import type { OrganizationAgent } from '@/lib/api/agents/interfaces'
import { simpleErrorToast } from '@/lib/primevue/data/toasts'

const props = defineProps<{
  agent: OrganizationAgent
  action: AgentProfileAction
  pairingKey?: string | null
}>()
const emit = defineEmits<{
  close: []
  updated: [agent: OrganizationAgent]
  rePaired: [response: AgentPairingResponse]
  deleted: []
}>()
const toast = useToast()
const saving = ref(false)
const updateVersionAtOpen = props.agent.client_update?.version
const confirmation = computed(() => {
  const { name, status } = props.agent
  switch (props.action) {
    case 'update-client':
      if (!updateVersionAtOpen) return null
      return {
        header: `Update the Prisma client to v${updateVersionAtOpen}?`,
        accept: 'Update',
        message: 'Active sessions finish on the current version.',
      }
    case 're-pair-confirm':
      return {
        accept: 'Re-pair',
        message: `A new pairing key is created for ${name}, to pair it on another machine.`,
      }
    case 'retire':
      return {
        accept: 'Retire',
        message: `${name} leaves all orbits and can no longer be assigned tasks.`,
      }
    case 'delete':
      return {
        accept: 'Delete',
        message:
          status === 'not_paired' && props.agent.harness === null
            ? `${name} was never paired. It is removed from the organization.`
            : `${name} is removed from the organization. This cannot be undone.`,
      }
    default:
      return null
  }
})

async function submit(payload?: UpdateAgentPayload): Promise<void> {
  if (saving.value) return
  saving.value = true
  const { organization_id, id } = props.agent
  try {
    switch (props.action) {
      case 'edit':
        if (payload) emit('updated', await api.agents.update(organization_id, id, payload))
        break
      case 're-pair-confirm':
        emit('rePaired', await api.agents.rePair(organization_id, id))
        break
      case 'update-client':
        if (updateVersionAtOpen) {
          emit('updated', await api.agents.updateClient(organization_id, id, updateVersionAtOpen))
        }
        break
      case 'retire':
        emit('updated', await api.agents.retire(organization_id, id))
        break
      case 'delete':
        await api.agents.delete(organization_id, id)
        emit('deleted')
        break
    }
  } catch (error) {
    toast.add(simpleErrorToast(getErrorMessage(error, 'Could not save agent changes')))
  } finally {
    saving.value = false
  }
}
</script>
