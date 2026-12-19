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
        @blur="touched = true"
      />
      <LuiFieldError :message="error" class="mt-2" />
    </form>
    <template #footer>
      <LuiButton label="Open Flow" :loading="loading" @click="open" />
    </template>
  </LuiDialog>
</template>

<script setup lang="ts">
import { LuiDialog, LuiInput, LuiButton, LuiFieldError } from '@luml/lui'
import { isAxiosError } from 'axios'
import { computed, ref, watch } from 'vue'
import { api } from '@/api/client'
import { page, saveSessionToken, sessionTokenRejected, tokenFromLaunchInput } from '@/api/session'

const launchUrl = ref('')
const loading = ref(false)
const touched = ref(false)
const serverError = ref<string | null>(null)
const token = computed(() => tokenFromLaunchInput(launchUrl.value))
const error = computed(() =>
  touched.value && !token.value
    ? 'Paste the whole link printed by lumlflow ui, including #session-token=…'
    : serverError.value,
)

async function open() {
  touched.value = true
  serverError.value = null
  if (!token.value) return
  loading.value = true
  saveSessionToken(token.value)
  try {
    await api.get('/groups', { params: { limit: 1 } })
    page.reload()
  } catch (e) {
    serverError.value =
      isAxiosError(e) && e.response?.status === 401
        ? 'This Flow does not accept that token. Copy the latest link from lumlflow ui.'
        : 'Flow did not answer. Check that lumlflow ui is still running.'
  } finally {
    loading.value = false
  }
}

watch(launchUrl, () => {
  serverError.value = null
})
</script>

<style scoped></style>
