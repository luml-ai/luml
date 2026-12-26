<template>
  <Dialog
    v-model:visible="visible"
    :header="apiKey ? 'Connect a new satellite' : 'Satellite API key'"
    :pt="dialogPt"
    modal
    :draggable="false"
  >
    <div>
      <div class="text">Use the pairing key to connect your Satellite.</div>
      <InputGroup>
        <InputText
          placeholder="API key"
          :value="inputValue"
          :disabled="!copyAvailable"
          readonly
          @input.prevent
        />
        <InputGroupAddon v-if="copyAvailable">
          <Button
            variant="text"
            severity="secondary"
            size="small"
            style="height: 100%"
            @click="copy"
          >
            <component :is="isCopied ? CopyCheck : Copy" :size="14" />
          </Button>
        </InputGroupAddon>
      </InputGroup>
      <div v-if="!currentApiKey" class="message">
        For security reasons, this key is no longer visible. Generate a new one if needed.
      </div>
    </div>
    <template #footer>
      <Button
        v-if="canRegenerate"
        label="Regenerate key"
        :loading="loading"
        :disabled="loading || !!organizationStore.readOnlyReason"
        v-tooltip.top="organizationStore.readOnlyReason"
        @click="generate"
      />
    </template>
  </Dialog>
</template>

<script setup lang="ts">
import type { DialogPassThroughOptions } from 'primevue'
import { Dialog, InputText, InputGroup, InputGroupAddon, Button, useToast } from 'primevue'
import { Copy, CopyCheck } from '@lucide/vue'
import { simpleErrorToast, simpleSuccessToast } from '@/lib/primevue/data/toasts'
import { getRateLimitMessage } from '@/helpers/helpers'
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

const dialogPt: DialogPassThroughOptions = {
  root: {
    style: 'width: 100%; max-width: 600px',
  },
  header: {
    style: 'text-transform: uppercase; font-size: 20px; padding: 36px 36px 12px;',
  },
  content: {
    style: 'padding: 0 36px;',
  },
  footer: {
    style: 'display: flex; justify-content: flex-end; padding: 28px 36px 36px;',
  },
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
const isCopied = ref(false)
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

const copyAvailable = computed(() => !!currentApiKey.value)

const inputValue = computed(() => {
  if (!currentApiKey.value) return 'dfssat_***************************************'
  if (currentApiKey.value.length > 20) {
    return currentApiKey.value.slice(0, 10) + '*******************' + currentApiKey.value.slice(-10)
  } else {
    return currentApiKey.value
  }
})

async function copy() {
  if (!currentApiKey.value) return
  try {
    await navigator.clipboard.writeText(currentApiKey.value)
    toast.add(simpleSuccessToast('API key copied to clipboard.'))
    isCopied.value = true
    setTimeout(() => {
      isCopied.value = false
    }, 1000)
  } catch {
    isCopied.value = false
    toast.add(simpleErrorToast('Failed to copy to clipboard'))
  }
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
  } catch (e) {
    if (requestId === generationId) {
      toast.add(simpleErrorToast(getRateLimitMessage(e) ?? 'Failed to generate API Key'))
    }
  } finally {
    if (requestId === generationId) loading.value = false
  }
}

watch(
  [visible, () => props.apiKey, () => props.satelliteId],
  ([isVisible, apiKey]) => {
    generationId++
    currentApiKey.value = isVisible ? apiKey : null
    isCopied.value = false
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
