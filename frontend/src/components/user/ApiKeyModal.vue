<template>
  <LuiDialog v-model:visible="show" style="width: 600px; padding: 18px">
    <template #header>
      <span style="font-size: 20px; text-transform: uppercase">Api key</span>
    </template>
    <div v-if="userStore.isUserApiKeyExist">
      <div class="description">Use the API key to access the platform programmatically.</div>
      <div class="form">
        <LuiInput
          aria-label="API key"
          :disabled="!apiKey"
          :model-value="apiKey || 'dfs_***************************************'"
          fluid
          readonly
        >
          <template #suffix>
            <LuiCopyableValue
              v-if="apiKey"
              :value="apiKey"
              label="Copy API key"
              :write-text="copy"
              :icon-size="14"
              variant="icon"
            />
          </template>
        </LuiInput>
        <LuiButton
          severity="secondary"
          class="remove-button"
          aria-label="Delete API key"
          :disabled="loading"
          @click="onDeleteClick"
        >
          <template #icon>
            <Trash2 :size="14" />
          </template>
        </LuiButton>
      </div>
      <div v-if="!apiKey" class="message">
        For security reasons, this key is no longer visible. Generate a new one if needed.
      </div>
    </div>
    <div v-else class="description">
      No API key yet. Click the button below to generate your first one.
    </div>
    <template #footer>
      <LuiButton
        :label="userStore.isUserApiKeyExist ? 'Regenerate key' : 'Generate key'"
        :loading="loading"
        @click="generate"
      />
    </template>
  </LuiDialog>
</template>

<script setup lang="ts">
import { LuiDialog, LuiInput, LuiCopyableValue, LuiButton, useToast, useConfirm } from '@luml/lui'
import { Trash2 } from '@lucide/vue'
import { ref } from 'vue'
import { simpleErrorToast, simpleSuccessToast } from '@/constants/toasts'
import { deleteAPIKeyConfirmOptions } from '@/constants/confirm'
import { useUserStore } from '@/stores/user'

const show = defineModel<boolean>('show')

const toast = useToast()
const confirm = useConfirm()
const userStore = useUserStore()

const loading = ref(false)
const apiKey = ref<null | string>(null)

async function generate(): Promise<void> {
  try {
    loading.value = true
    apiKey.value = await userStore.createApiKey()
    toast.add(simpleSuccessToast('A new API key has been generated successfully.'))
  } catch {
    toast.add(simpleErrorToast('Failed to generate API Key'))
  } finally {
    loading.value = false
  }
}

async function copy(value: string): Promise<void> {
  await navigator.clipboard.writeText(value)
  toast.add(simpleSuccessToast('API key copied to clipboard.'))
}

function onDeleteClick(): void {
  confirm.require(deleteAPIKeyConfirmOptions(remove))
}

async function remove(): Promise<void> {
  try {
    loading.value = true
    await userStore.deleteApiKey()
    apiKey.value = null
    toast.add(simpleSuccessToast('API key was deleted.'))
  } catch {
    toast.add(simpleErrorToast('Failed to delete API key'))
  } finally {
    loading.value = false
  }
}
</script>

<style scoped>
.description {
  color: var(--p-text-muted-color);
}

.form {
  padding-top: 28px;
  display: flex;
  gap: 16px;
  margin-bottom: 8px;
}

.remove-button {
  flex: 0 0 auto;
}

.message {
  font-size: 12px;
  color: var(--p-text-muted-color);
}
</style>
