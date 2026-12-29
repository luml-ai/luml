<template>
  <LuiDialog
    v-model:visible="visible"
    :header="apiKey ? 'Connect a new satellite' : 'Satellite API key'"
    style="width: 600px; --p-dialog-header-padding: 36px; --p-dialog-title-font-size: 20px"
  >
    <div>
      <div class="text">Use the pairing key to connect your Satellite.</div>
      <LuiInput
        placeholder="API key"
        :model-value="inputValue"
        :disabled="!currentApiKey"
        readonly
        fluid
      >
        <template #suffix>
          <LuiCopyableValue
            v-if="currentApiKey"
            :key="currentApiKey"
            :value="currentApiKey"
            variant="icon"
            :icon-size="14"
            :write-text="copy"
          />
        </template>
      </LuiInput>
      <div v-if="!currentApiKey" class="message">
        For security reasons, this key is no longer visible. Generate a new one if needed.
      </div>
    </div>
    <template #footer>
      <LuiButton
        v-if="canRegenerate"
        label="Regenerate key"
        aria-label="Regenerate key"
        :loading="loading"
        :disabled="loading || !!organizationStore.readOnlyReason"
        v-tooltip.top="organizationStore.readOnlyReason"
        @click="generate"
      />
    </template>
  </LuiDialog>
</template>

<script setup lang="ts">
import { LuiDialog, LuiInput, LuiCopyableValue, LuiButton, useToast } from '@luml/lui'
import { simpleErrorToast, simpleSuccessToast } from '@/constants/toasts'
import { computed, onBeforeUnmount, ref, watch } from 'vue'
import { useOrbitsStore } from '@/stores/orbits'
import { useOrganizationStore } from '@/stores/organization'
import { PermissionEnum } from '@/lib/api/api.interfaces'
import { useSatellitesStore } from '@/stores/satellites'
import { useRoute } from 'vue-router'

type Props = {
  apiKey: string | null
  satelliteId: string
}

const toast = useToast()
const route = useRoute()
const satellitesStore = useSatellitesStore()
const orbitsStore = useOrbitsStore()
const organizationStore = useOrganizationStore()
const canRegenerate = computed(
  () => !!orbitsStore.getCurrentOrbitPermissions?.satellite?.includes(PermissionEnum.update),
)

const props = defineProps<Props>()
const visible = defineModel<boolean>('visible')

const currentApiKey = ref<string | null>(null)
const loading = ref(false)
let generationId = 0

const organizationId = computed(() => {
  const param = route.params.organizationId
  if (!param) throw new Error('Current organization was not found')
  return typeof param === 'string' ? param : param[0]
})
const orbitId = computed(() => {
  const param = route.params.id
  if (!param) throw new Error('Current orbit was not found')
  return typeof param === 'string' ? param : param[0]
})

const inputValue = computed(() => {
  if (!currentApiKey.value) return 'dfssat_***************************************'
  if (currentApiKey.value.length > 20) {
    return currentApiKey.value.slice(0, 10) + '*******************' + currentApiKey.value.slice(-10)
  } else {
    return currentApiKey.value
  }
})

async function copy(key: string): Promise<void> {
  await navigator.clipboard.writeText(key)
  toast.add(simpleSuccessToast('API key copied to clipboard.'))
}

async function generate() {
  if (!canRegenerate.value) return
  const requestId = ++generationId
  try {
    loading.value = true
    const { key } = await satellitesStore.regenerateApiKey(
      organizationId.value,
      orbitId.value,
      props.satelliteId,
    )
    if (requestId !== generationId) return
    currentApiKey.value = key
    toast.add(simpleSuccessToast('A new API key has been generated successfully.'))
  } catch {
    if (requestId === generationId) toast.add(simpleErrorToast('Failed to generate API Key'))
  } finally {
    if (requestId === generationId) loading.value = false
  }
}

watch(
  [visible, () => props.apiKey, () => props.satelliteId],
  ([isVisible, apiKey]) => {
    generationId++
    currentApiKey.value = isVisible ? apiKey : null
    loading.value = false
  },
  { immediate: true },
)

onBeforeUnmount(() => {
  generationId++
})
</script>

<style scoped>
.text {
  color: var(--p-text-muted-color);
  margin-bottom: 28px;
}

.message {
  padding-top: 7px;
  font-size: 12px;
  color: var(--p-text-muted-color);
}
</style>
