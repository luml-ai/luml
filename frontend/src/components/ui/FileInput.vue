<template>
  <LuiFileDropZone
    :input-id="id"
    :model-value="file.name && file.size != null ? { name: file.name, size: file.size } : null"
    :accept="accept"
    :accept-text="acceptText"
    :upload-text="uploadText"
    :loading="loading"
    :loading-message="loadingMessage"
    :error="error ? 'Something went wrong. Please check your file and try again.' : undefined"
    @update:model-value="
      (selected) => (selected ? emit('selectFile', selected) : emit('removeFile'))
    "
    @reject="toast.add(incorrectFileTypeErrorToast)"
  >
    <template v-if="successMessageOnly" #success>{{ successMessageOnly }}</template>
    <template v-if="successMessageOnly && successRemoveText" #remove>
      <span class="link">{{ successRemoveText }}</span>
    </template>
  </LuiFileDropZone>
</template>

<script setup lang="ts">
import { LuiFileDropZone, useToast } from '@luml/lui'
import { incorrectFileTypeErrorToast } from '@/constants/toasts'

const toast = useToast()

type Emits = {
  selectFile: [File]
  removeFile: []
}
type Props = {
  file: {
    name?: string
    size?: number
  }
  error: boolean
  id: string
  acceptText: string
  uploadText: string
  accept?: string[]
  loading?: boolean
  loadingMessage?: string
  successMessageOnly?: string
  successRemoveText?: string
}

defineProps<Props>()
const emit = defineEmits<Emits>()
</script>
