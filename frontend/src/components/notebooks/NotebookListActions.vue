<template>
  <LuiMenu :model="menuItems" align="end">
    <template #trigger>
      <LuiButton variant="text" severity="secondary" rounded aria-label="Instance actions">
        <template #icon><EllipsisVertical :size="14" /></template>
      </LuiButton>
    </template>
  </LuiMenu>
  <LuiDialog
    v-model:visible="visible"
    modal
    header="RENAME INSTANCE"
    style="width: 500px; --p-dialog-header-padding: 28px; --p-dialog-title-font-size: 20px"
  >
    <NotebookCreateUpdateForm
      v-if="editData"
      update-mode
      :initial-data="editData"
      @submit="onUpdateSubmit"
    >
    </NotebookCreateUpdateForm>
  </LuiDialog>
</template>

<script setup lang="ts">
import { getErrorMessage } from '@/helpers/helpers'
import type { MenuItem } from '@luml/lui'
import type { Notebook } from '@/lib/databases/database.interfaces'
import { LuiMenu, LuiButton, LuiDialog, useConfirm, useToast } from '@luml/lui'
import { DatabaseBackup, PenLine, Trash2, EllipsisVertical } from '@lucide/vue'
import { ref } from 'vue'
import { useNotebooksStore } from '@/stores/notebooks'
import NotebookCreateUpdateForm from './NotebookCreateUpdateForm.vue'

type Props = {
  notebook: Notebook
}

const props = defineProps<Props>()

const confirm = useConfirm()
const toast = useToast()
const notebooksStore = useNotebooksStore()

const menuItems: MenuItem[] = [
  {
    label: 'Backup',
    icon: DatabaseBackup,
    disabled: false,
    command() {
      onBackupClick()
    },
  },
  {
    label: 'Rename',
    icon: PenLine,
    command() {
      onEditClick()
    },
  },
  {
    label: 'Delete',
    icon: Trash2,
    command() {
      onDeleteClick()
    },
  },
]

const visible = ref(false)
const editData = ref<{ fullname?: string } | null>()

function onDeleteClick() {
  confirm.require({
    header: 'Delete this instance?',
    message:
      'Deleting this instance will remove all associated models. This action cannot be undone.',
    acceptProps: {
      label: 'delete',
      severity: 'warn',
      variant: 'outlined',
    },
    rejectProps: {
      label: 'cancel',
    },
    accept: async () => {
      try {
        await notebooksStore.remove(props.notebook.name)
        toast.add({
          severity: 'success',
          summary: 'Success',
          detail: 'Notebook deleted',
          life: 2000,
        })
      } catch (e: unknown) {
        toast.add({
          severity: 'error',
          summary: 'Error',
          detail: getErrorMessage(e, 'Failed to delete the instance'),
        })
      }
    },
  })
}
function onEditClick() {
  editData.value = { ...props.notebook }
  visible.value = true
}
async function onUpdateSubmit(payload: { fullname: string }) {
  visible.value = false
  await notebooksStore.edit({ ...editData.value, fullname: payload.fullname })
  toast.add({ severity: 'success', summary: 'Success', detail: 'Notebook info saved', life: 2000 })
}
function onBackupClick() {
  confirm.require({
    header: 'Create backup?',
    message: 'Your data is only stored in your browser. Make a backup to avoid losing it.',
    acceptProps: {
      label: 'confirm',
    },
    rejectProps: {
      label: 'cancel',
      severity: 'secondary',
    },
    accept: async () => {
      try {
        const skippedFiles = await notebooksStore.createBackup(props.notebook.name)
        if (skippedFiles.length) {
          toast.add({
            severity: 'warn',
            summary: 'Backup is incomplete',
            detail: `These files could not be read and are not in the backup: ${skippedFiles.join(', ')}`,
          })
        }
      } catch (e: unknown) {
        toast.add({
          severity: 'error',
          summary: 'Error',
          detail: getErrorMessage(e, 'Failed to create a backup'),
          life: 2000,
        })
      }
    },
  })
}
</script>

<style scoped></style>
