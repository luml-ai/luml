<template>
  <LuiDialog
    :visible="sessionTokenRejected"
    :closable="false"
    :close-on-escape="false"
    class="w-[600px]! rounded-lg!"
  >
    <template #header><span class="uppercase">Open this Flow</span></template>
    <div class="mb-6 text-muted-color">
      This Flow only opens with the link that <code>lumlflow ui</code> printed when it started. Open
      that link, or paste it here.
    </div>
    <form @submit.prevent="open">
      <LuiInput
        id="flow-launch-url"
        v-model="launchUrl"
        placeholder="http://127.0.0.1:5000/#session-token=…"
        fluid
        :invalid="!!error"
      />
      <LuiMessage v-if="error" severity="error" size="small" variant="simple" class="mt-2">
        {{ error }}
      </LuiMessage>
    </form>
    <template #footer>
      <LuiButton label="Open Flow" :loading="loading" @click="open" />
    </template>
  </LuiDialog>
</template>

<script setup lang="ts">
import { LuiDialog, LuiInput, LuiButton, LuiMessage } from '@luml/lui'
import { isAxiosError } from 'axios'
import { ref, watch } from 'vue'
import { api } from '@/api/client'
import { page, saveSessionToken, sessionTokenRejected, tokenFromLaunchInput } from '@/api/session'

const launchUrl = ref('')
const loading = ref(false)
const error = ref<string | null>(null)

async function open() {
  error.value = null
  const token = tokenFromLaunchInput(launchUrl.value)
  if (!token) {
    error.value = 'Paste the whole link printed by lumlflow ui, including #session-token=…'
    return
  }
  loading.value = true
  saveSessionToken(token)
  try {
    await api.get('/groups', { params: { limit: 1 } })
    page.reload()
  } catch (e) {
    error.value =
      isAxiosError(e) && e.response?.status === 401
        ? 'This Flow does not accept that token. Copy the latest link from lumlflow ui.'
        : 'Flow did not answer. Check that lumlflow ui is still running.'
  } finally {
    loading.value = false
  }
}

watch(launchUrl, () => {
  error.value = null
})
</script>

<style scoped></style>
