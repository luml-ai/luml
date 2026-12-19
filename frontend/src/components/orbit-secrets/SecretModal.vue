<template>
  <LuiDialog v-model:visible="visible" style="width: 600px; --p-dialog-header-padding: 36px">
    <template #header><span style="text-transform: uppercase">Key</span></template>
    <LuiInput
      :model-value="loading ? 'Loading...' : secretValue || SECRET_MASK"
      :disabled="loading"
      aria-label="Secret key"
      fluid
      readonly
    >
      <template #suffix>
        <LuiButton
          variant="text"
          severity="secondary"
          aria-label="Copy secret"
          :disabled="!secretValue"
          @click="copySecret"
        >
          <template #icon><Copy :size="14" /></template>
        </LuiButton>
      </template>
    </LuiInput>
  </LuiDialog>
</template>

<script setup lang="ts">
import { ref, watch } from 'vue'
import { LuiDialog, LuiInput, LuiButton, useToast } from '@luml/lui'
import { Copy } from '@lucide/vue'
import { simpleErrorToast, simpleSuccessToast } from '@/constants/toasts'
import type { OrbitSecret } from '@/lib/api/orbit-secrets/interfaces'
import { useSecretsStore } from '@/stores/orbit-secrets'
import { useOrbitsStore } from '@/stores/orbits'
import { SECRET_MASK } from './secretMask'

interface Props {
  secret: OrbitSecret | null
}
const props = defineProps<Props>()
const visible = defineModel<boolean>('visible')

const toast = useToast()
const secretsStore = useSecretsStore()
const orbitsStore = useOrbitsStore()
const secretValue = ref('')
const loading = ref(false)

watch(
  [visible, () => props.secret?.id],
  async ([isVisible, secretId], _, onCleanup) => {
    secretValue.value = ''
    loading.value = false
    const orbit = orbitsStore.currentOrbitDetails
    if (!isVisible || !secretId || !orbit?.organization_id || !orbit?.id) return

    let active = true
    onCleanup(() => {
      active = false
    })

    try {
      loading.value = true
      const fullSecret = await secretsStore.getSecretById(orbit.organization_id, orbit.id, secretId)
      if (active) secretValue.value = fullSecret?.value || ''
    } catch {
      if (active) {
        secretValue.value = ''
        toast.add(simpleErrorToast('You don’t have access to view this key.'))
      }
    } finally {
      if (active) loading.value = false
    }
  },
  { immediate: true },
)

async function copySecret(): Promise<void> {
  if (!secretValue.value) return
  try {
    await navigator.clipboard.writeText(secretValue.value)
    toast.add(simpleSuccessToast('Secret copied to clipboard'))
  } catch (e) {
    toast.add(simpleErrorToast('Failed to copy secret'))
    console.error('Copy secret error:', e)
  }
}
</script>
