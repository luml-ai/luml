<template>
  <div>
    <span
      v-if="!store.isDirectoryLoading && store.isReadOnlyListing"
      class="flex items-center gap-1.5 text-sm text-muted-color"
    >
      <Lock :size="14" />Experiment store · read-only
    </span>
    <template v-else-if="!store.isDirectoryLoading && store.currentDirectory">
      <LuiButton
        v-if="store.isNotebookListing"
        label="New notebook"
        size="small"
        severity="secondary"
        variant="outlined"
        @click="flowDialog?.open()"
      >
        <template #icon><Plus :size="14" /></template>
      </LuiButton>
      <LuiSplitButton
        v-else
        label="New notebook"
        size="small"
        severity="secondary"
        variant="outlined"
        class="[--p-button-icon-only-width:2rem]"
        :model="entries"
        @click="flowDialog?.open()"
      >
        <template #icon><Plus :size="14" /></template>
      </LuiSplitButton>
    </template>
    <CreateNewFlow ref="flowDialog" :existing-names="existingFlowNames" />
    <CreateEntryDialog
      v-if="createType && store.currentDirectory"
      :type="createType"
      :directory="store.currentDirectory"
      @close="createType = null"
      @created="created"
    />
  </div>
</template>

<script setup lang="ts">
import { computed, ref, useTemplateRef, watch } from 'vue'
import { LuiButton, LuiSplitButton, useToast, type MenuItem } from '@luml/lui'
import { FilePlus, FolderPlus, Lock, Plus } from '@lucide/vue'
import CreateNewFlow from '@/components/workspace/CreateNewFlow.vue'
import CreateEntryDialog from '@/components/workspace/folder/CreateEntryDialog.vue'
import { operationError } from '@/components/workspace/folder/operations'
import { useWorkspaceStore } from '@/store/workspace'
import { errorToast } from '@/toasts'

const emit = defineEmits<{ 'created-file': [path: string] }>()
const store = useWorkspaceStore()
const toast = useToast()
const flowDialog = useTemplateRef('flowDialog')
const createType = ref<'file' | 'folder' | null>(null)
const existingFlowNames = computed(() =>
  store.sortedItems
    .filter((item) => item.type === 'flow')
    .map((item) => item.entryName ?? item.name),
)
const entries: MenuItem[] = [
  { label: 'New folder', icon: FolderPlus, command: () => (createType.value = 'folder') },
  { label: 'New file', icon: FilePlus, command: () => (createType.value = 'file') },
]

watch(
  () => store.currentDirectory,
  () => (createType.value = null),
)

async function created(path: string) {
  const directory = store.currentDirectory
  const file = createType.value === 'file'
  createType.value = null
  try {
    await store.refreshDirectory()
  } catch (error) {
    toast.add(errorToast(operationError(error)))
  }
  if (file && directory === store.currentDirectory) emit('created-file', path)
}
</script>
