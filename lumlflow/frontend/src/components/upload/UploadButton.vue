<template>
  <LuiButton
    :label="props.artifactKind ? `Upload ${props.artifactKind} to LUML` : 'Upload to LUML'"
    :size="props.artifactKind ? 'small' : undefined"
    severity="secondary"
    @click="uploadClick"
    :loading="loading"
  >
    <template #icon>
      <CloudUploadIcon :size="14" />
    </template>
  </LuiButton>
  <UploadModal v-model:visible="visible" v-bind="props" />
</template>

<script setup lang="ts">
import type { UploadModalProps } from './upload.interface'
import { LuiButton, useToast } from '@luml/lui'
import { CloudUploadIcon } from '@lucide/vue'
import { ref } from 'vue'
import { useAuthStore } from '@/store/auth'
import { errorToast } from '@/toasts'
import UploadModal from './UploadModal.vue'

const props = defineProps<UploadModalProps>()

const authStore = useAuthStore()
const toast = useToast()

const visible = ref<boolean>(false)
const loading = ref<boolean>(false)

async function uploadClick() {
  loading.value = true
  let hasKey: boolean
  try {
    hasKey = await authStore.checkAuth()
  } catch (error) {
    toast.add(errorToast(error))
    return
  } finally {
    loading.value = false
  }
  // Without a key, ask for one and open the upload dialog once it is saved.
  visible.value = hasKey || (await authStore.requestApiKey('missing'))
}
</script>
