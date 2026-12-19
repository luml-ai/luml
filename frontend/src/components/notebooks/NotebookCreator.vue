<template>
  <div>
    <LuiButton label="Create instance" @click="visible = true" />
    <LuiDialog
      v-model:visible="visible"
      modal
      header="CREATE A NEW INSTANCE"
      style="width: 500px; --p-dialog-header-padding: 28px; --p-dialog-title-font-size: 20px"
    >
      <NotebookCreateUpdateForm :loading="loading" @submit="onSubmit"></NotebookCreateUpdateForm>
    </LuiDialog>
  </div>
</template>

<script setup lang="ts">
import { ref } from 'vue'
import { LuiButton, LuiDialog, useToast } from '@luml/lui'
import NotebookCreateUpdateForm from './NotebookCreateUpdateForm.vue'
import { useNotebooksStore } from '@/stores/notebooks'
import { getErrorMessage } from '@/helpers/helpers'
import { simpleErrorToast } from '@/constants/toasts'

const notebooksStore = useNotebooksStore()
const toast = useToast()

const visible = ref(false)
const loading = ref(false)

async function onSubmit(payload: { fullname: string }) {
  loading.value = true
  try {
    await notebooksStore.create(payload)
    visible.value = false
    toast.add({ severity: 'success', summary: 'Success', detail: 'Instance Created', life: 2000 })
  } catch (error) {
    toast.add(simpleErrorToast(getErrorMessage(error)))
  } finally {
    loading.value = false
  }
}
</script>

<style scoped></style>
