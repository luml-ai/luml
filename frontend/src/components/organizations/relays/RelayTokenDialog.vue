<template>
  <LuiDialog
    :visible="true"
    style="width: 640px; padding: 24px; --p-dialog-header-padding: 12px"
    @update:visible="emit('close')"
  >
    <template #header><span class="dialog-title">Relay token</span></template>
    <div class="text">Copy the token now. You cannot see it again.</div>
    <LuiInput :model-value="maskedToken" readonly fluid aria-label="Relay token">
      <template #suffix>
        <LuiCopyableValue
          :value="token"
          variant="icon"
          label="Copy token"
          :write-text="(text: string) => copy(text, 'Token')"
          :icon-size="14"
        />
      </template>
    </LuiInput>
    <div class="section-title">
      <span>Environment</span>
      <LuiCopyableValue
        :value="environmentFor(token)"
        variant="icon"
        label="Copy environment"
        :write-text="(text: string) => copy(text, 'Environment')"
        :icon-size="14"
      />
    </div>
    <pre class="code">{{ environmentFor(maskedToken) }}</pre>
    <div class="section-title">
      <span>Run command</span>
      <LuiCopyableValue
        :value="commandFor(token)"
        variant="icon"
        label="Copy command"
        :write-text="(text: string) => copy(text, 'Command')"
        :icon-size="14"
      />
    </div>
    <pre class="code">{{ commandFor(maskedToken) }}</pre>
    <div class="note">
      The base domain needs a wildcard DNS record and a wildcard certificate. Put TLS in front of
      the relay.
    </div>
    <template #footer>
      <LuiButton label="Done" @click="emit('close')" />
    </template>
  </LuiDialog>
</template>

<script setup lang="ts">
import { LuiDialog, LuiInput, LuiCopyableValue, LuiButton, useToast } from '@luml/lui'
import { computed } from 'vue'
import { simpleSuccessToast } from '@/constants/toasts'

const RELAY_IMAGE = 'ghcr.io/luml-ai/luml-relay:latest'
const RELAY_PORT = 8080

type Props = {
  token: string
}

const props = defineProps<Props>()
const emit = defineEmits<{ close: [] }>()

const toast = useToast()
const lumlBaseUrl = import.meta.env.VITE_API_URL

const maskedToken = computed(() => {
  if (props.token.length <= 20) return props.token
  return props.token.slice(0, 10) + '*******************' + props.token.slice(-6)
})

function environmentFor(token: string): string {
  return `LUML_BASE_URL=${lumlBaseUrl}\nLUML_RELAY_TOKEN=${token}`
}

function commandFor(token: string): string {
  return (
    `docker run -d -p ${RELAY_PORT}:${RELAY_PORT} \\\n` +
    `  -e LUML_BASE_URL=${lumlBaseUrl} \\\n` +
    `  -e LUML_RELAY_TOKEN=${token} \\\n` +
    `  ${RELAY_IMAGE}`
  )
}

async function copy(text: string, what: string): Promise<void> {
  await navigator.clipboard.writeText(text)
  toast.add(simpleSuccessToast(`${what} copied to clipboard.`))
}
</script>

<style scoped>
.dialog-title {
  text-transform: uppercase;
  font-size: 20px;
}
.text {
  color: var(--p-text-muted-color);
  margin-bottom: 20px;
}
.section-title {
  display: flex;
  align-items: center;
  justify-content: space-between;
  min-height: 30px;
  margin: 20px 0 7px;
  font-size: 14px;
}
.code {
  margin: 0;
  padding: 12px;
  border-radius: 8px;
  background: var(--p-content-hover-background);
  font-size: 12px;
  white-space: pre-wrap;
  word-break: break-all;
}
.note {
  padding-bottom: 16px;
  padding-top: 12px;
  font-size: 12px;
  color: var(--p-text-muted-color);
}
</style>
