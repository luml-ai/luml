<template>
  <p v-if="error" role="alert">{{ error }}</p>
  <ModelAttachments
    v-else-if="provider && !provider.isEmpty()"
    :provider="provider"
    class="attachments"
  />
  <p v-else-if="empty || provider" class="text-muted-color">This experiment has no attachments.</p>
  <LuiSkeleton v-else height="16rem" />
</template>

<script setup lang="ts">
import { onBeforeUnmount, onMounted, ref, shallowRef } from 'vue'
import { ModelAttachments, type TarAttachmentsProvider } from '@luml/attachments'
import { LuiSkeleton } from '@luml/lui'
import type { ArchiveFile } from '@/api/slices/workspace/workspace.interface'
import { archiveAttachments } from '@/helpers/archiveAttachments'
import { getErrorMessage } from '@/helpers/errors'

// `version`: the archive's as inspected; every read is bound to it.
const props = defineProps<{ path: string; files: ArchiveFile[]; version?: string }>()
const emit = defineEmits<{ changed: [] }>()
const provider = shallowRef<TarAttachmentsProvider>()
const error = ref('')
const empty = ref(false)
const controller = new AbortController()
onBeforeUnmount(() => controller.abort())

onMounted(async () => {
  try {
    const result = await archiveAttachments(props, controller.signal, () => emit('changed'))
    if (result) provider.value = result
    else empty.value = true
  } catch (failure) {
    if (controller.signal.aborted) return
    error.value = getErrorMessage(failure)
  }
})
</script>

<style scoped>
.attachments {
  height: calc(100vh - 260px);
}
</style>
