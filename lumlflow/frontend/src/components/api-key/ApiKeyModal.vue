<template>
  <LuiDialog
    :visible="visible"
    dismissable-mask
    class="w-[600px]! rounded-lg!"
    @update:visible="onVisibleChange"
  >
    <template #header><span class="uppercase">LUML API key</span></template>
    <div class="mb-6 text-muted-color" v-html="textContent"></div>
    <div>
      <LuiInput v-model="apiKey" placeholder="Enter api key" fluid :invalid="!!error" />
      <LuiMessage v-if="error" severity="error" size="small" variant="simple" class="mt-2">
        {{ error }}
      </LuiMessage>
    </div>
    <template #footer>
      <LuiButton :label="buttonLabel" :loading="loading" @click="add" />
    </template>
  </LuiDialog>
</template>

<script setup lang="ts">
import { LuiDialog, LuiInput, LuiButton, LuiMessage, useToast } from '@luml/lui'
import { API_KEY_SCHEMA } from './data'
import { computed, ref, watch } from 'vue'
import { useAuthStore } from '@/store/auth'
import { AxiosError } from 'axios'
import { getErrorMessage } from '@/helpers/errors'
import { apiService } from '@/api/api.service'
import z from 'zod'
import { successToast } from '@/toasts'
import { LUML_API_KEY_URL } from '@/helpers/luml'

const authStore = useAuthStore()
const toast = useToast()
const visible = computed(() => authStore.apiKeyModalVisible)

const apiKey = ref<string | null>(null)
const loading = ref<boolean>(false)
const error = ref<string | null>(null)

const settingsLink = `<a href="${LUML_API_KEY_URL}" target="_blank" class="text-primary underline">LUML account settings</a>`

const textContent = computed(() => {
  if (authStore.apiKeyReason === 'missing') {
    return `A LUML API key is needed to upload. You can create one in your ${settingsLink}.`
  }
  if (authStore.apiKeyReason === 'invalid') {
    return `The saved LUML API key is not valid. Enter a new one from your ${settingsLink}.`
  }
  if (authStore.isAuthenticated) {
    return `You can change your API key to connect to another LUML account`
  } else {
    return `
      It looks like you haven't provided your API key yet. You can generate one in your
      ${settingsLink}
    `
  }
})

const buttonLabel = computed(() => {
  if (authStore.isAuthenticated) {
    return 'Save changes'
  } else {
    return 'Add key'
  }
})

async function add() {
  resetError()
  if (!apiKey.value) {
    error.value = 'API key is required'
    return
  }
  loading.value = true
  try {
    API_KEY_SCHEMA.parse(apiKey.value)
    await authStore.setApiKey(apiKey.value)
    await apiService.checkAuth()
    authStore.hideApiKeyModal()
    toast.add(successToast('Authorization with the AРI key was successful!'))
  } catch (e) {
    if (e instanceof z.ZodError) {
      error.value = e.issues[0].message
    } else if (e instanceof AxiosError) {
      error.value = getErrorMessage(e)
    }
  } finally {
    loading.value = false
  }
}

function resetError() {
  error.value = null
}

watch(apiKey, () => {
  error.value = null
})

watch(visible, (v) => {
  if (!v) {
    apiKey.value = null
    error.value = null
  }
})

function onVisibleChange(visible: boolean) {
  if (visible) {
    authStore.showApiKeyModal()
  } else {
    authStore.hideApiKeyModal()
  }
}
</script>

<style scoped></style>
