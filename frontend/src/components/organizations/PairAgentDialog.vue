<template>
  <LuiDialog
    :visible="true"
    :header="header"
    style="width: min(600px, calc(100vw - 32px)); --p-dialog-header-padding: 28px"
    :closable="!loading"
    :close-on-escape="!loading"
    @update:visible="emit('close')"
  >
    <p class="description">Use the pairing key to connect your agent.</p>
    <LuiInput
      aria-label="Pairing key"
      :model-value="copyFailed ? pairingKey : maskedKey"
      readonly
      :disabled="!pairingKey"
      fluid
    >
      <template v-if="pairingKey" #suffix>
        <LuiButton
          variant="text"
          severity="secondary"
          size="small"
          :aria-label="copied ? 'Pairing key copied' : 'Copy pairing key'"
          @click="copy"
        >
          <component :is="copied ? CopyCheck : Copy" :size="14" />
        </LuiButton>
      </template>
    </LuiInput>
    <p v-if="pairingKey" class="hint waiting">
      <AgentStatus status="not_paired" compact /> Waiting for {{ agent.name }} to connect.
    </p>
    <p v-else class="hint">
      For security reasons, this key is no longer visible. Generate a new one if needed.
    </p>
    <template #footer>
      <LuiButton v-if="pairingKey" label="Done" @click="emit('close')" />
      <LuiButton
        v-else
        label="Regenerate key"
        :disabled="disabled || loading"
        :loading="loading"
        @click="regenerate"
      />
    </template>
  </LuiDialog>
</template>

<script setup lang="ts">
import { computed, ref } from 'vue'
import { LuiButton, LuiDialog, LuiInput, useToast } from '@luml/lui'
import { Copy, CopyCheck } from '@lucide/vue'
import { api } from '@/lib/api'
import { getErrorMessage } from '@/helpers/helpers'
import { simpleErrorToast } from '@/constants/toasts'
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
