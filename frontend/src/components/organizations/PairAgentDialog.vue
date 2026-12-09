<template>
  <Dialog
    :visible="true"
    :header="header"
    modal
    :draggable="false"
    :pt="dialogPt"
    :closable="!loading"
    :close-on-escape="!loading"
    @update:visible="emit('close')"
  >
    <p class="description">Use the pairing key to connect your agent.</p>
    <InputGroup>
      <InputText
        aria-label="Pairing key"
        :value="copyFailed ? pairingKey : maskedKey"
        readonly
        :disabled="!pairingKey"
      />
      <InputGroupAddon v-if="pairingKey">
        <Button
          variant="text"
          severity="secondary"
          size="small"
          :aria-label="copied ? 'Pairing key copied' : 'Copy pairing key'"
          @click="copy"
        >
          <component :is="copied ? CopyCheck : Copy" :size="14" />
        </Button>
      </InputGroupAddon>
    </InputGroup>
    <p v-if="pairingKey" class="hint waiting">
      <AgentStatus status="not_paired" compact /> Waiting for {{ agent.name }} to connect.
    </p>
    <p v-else class="hint">
      For security reasons, this key is no longer visible. Generate a new one if needed.
    </p>
    <template #footer>
      <Button v-if="pairingKey" label="Done" @click="emit('close')" />
      <Button
        v-else
        label="Regenerate key"
        :disabled="disabled || loading"
        :loading="loading"
        @click="regenerate"
      />
    </template>
  </Dialog>
</template>

<script setup lang="ts">
import { computed, ref } from 'vue'
import { Button, Dialog, InputGroup, InputGroupAddon, InputText, useToast } from 'primevue'
import { Copy, CopyCheck } from '@lucide/vue'
import { api } from '@/lib/api'
import { getErrorMessage } from '@/helpers/helpers'
import { simpleErrorToast } from '@/lib/primevue/data/toasts'
import AgentStatus from '@/components/agents/AgentStatus.vue'
import type { OrganizationAgent } from '@/lib/api/agents/interfaces'

const props = withDefaults(
  defineProps<{
    agent: OrganizationAgent
    initialKey: string | null
    disabled?: boolean
    header?: string
  }>(),
  { header: 'Pair agent' },
)
const emit = defineEmits<{ close: [] }>()
const toast = useToast()
const pairingKey = ref(props.initialKey)
const loading = ref(false)
const copied = ref(false)
const copyFailed = ref(false)
const maskedKey = computed(() =>
  pairingKey.value
    ? pairingKey.value.slice(0, 10) + '*******************' + pairingKey.value.slice(-10)
    : 'pair_***************************************',
)
const dialogPt = {
  root: { style: 'width: min(600px, calc(100vw - 32px))' },
  header: { style: 'text-transform: uppercase; padding: 36px 36px 12px' },
  content: { style: 'padding: 0 36px' },
  footer: { style: 'padding: 28px 36px 36px' },
}

async function copy() {
  if (!pairingKey.value) return
  try {
    await navigator.clipboard.writeText(pairingKey.value)
    copied.value = true
    copyFailed.value = false
  } catch {
    copied.value = false
    copyFailed.value = true
    toast.add(simpleErrorToast('Clipboard unavailable. Select and copy the pairing key manually.'))
  }
}

async function regenerate() {
  if (loading.value || props.disabled) return
  loading.value = true
  try {
    const response = await api.agents.regenerateKey(props.agent.organization_id, props.agent.id)
    pairingKey.value = response.pairing_key
  } catch (error) {
    toast.add(simpleErrorToast(getErrorMessage(error, 'Failed to regenerate pairing key')))
  } finally {
    loading.value = false
  }
}
</script>

<style scoped>
.description {
  color: var(--p-text-muted-color);
  margin-bottom: 28px;
}
.hint {
  color: var(--p-text-muted-color);
  font-size: 12px;
  padding-top: 7px;
}
.waiting {
  display: flex;
  align-items: center;
  gap: 8px;
  padding-top: 12px;
}
</style>
