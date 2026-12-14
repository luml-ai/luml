<script setup lang="ts">
import { ref } from 'vue'
import { LuiDialog, LuiInput, LuiButton } from '@luml/lui'
import { Plus } from '@lucide/vue'
import FolderPicker from './FolderPicker.vue'
import { api } from '@/lib/api'
import { getErrorMessage } from '@/helpers/helpers'

defineProps<{
  visible: boolean
}>()

const emit = defineEmits<{
  close: []
  created: []
}>()

const name = ref('')
const path = ref('')
const error = ref('')

async function submit() {
  error.value = ''
  if (!name.value.trim()) {
    error.value = 'Name is required'
    return
  }
  if (!path.value.trim()) {
    error.value = 'Repository path is required'
    return
  }
  try {
    await api.dataAgent.createRepository({ name: name.value.trim(), path: path.value })
    name.value = ''
    path.value = ''
    emit('created')
  } catch (e: unknown) {
    error.value = getErrorMessage(e, 'Failed to create repository')
  }
}
</script>

<template>
  <LuiDialog
    :visible="visible"
    header="New Repository"
    modal
    :style="{ width: '450px' }"
    @update:visible="!$event && emit('close')"
  >
    <div class="form">
      <div class="field">
        <label class="label">Name</label>
        <LuiInput v-model="name" placeholder="my-repo" class="w-full" />
      </div>
      <div class="field">
        <label class="label">Repository Path</label>
        <FolderPicker v-model="path" />
      </div>
      <div v-if="error" class="error">{{ error }}</div>
    </div>
    <template #footer>
      <LuiButton severity="secondary" @click="emit('close')">
        <span>Cancel</span>
      </LuiButton>
      <LuiButton @click="submit">
        <Plus :size="14" />
        <span>Add</span>
      </LuiButton>
    </template>
  </LuiDialog>
</template>

<style scoped>
.form {
  display: flex;
  flex-direction: column;
  gap: 12px;
}

.field {
  display: flex;
  flex-direction: column;
  gap: 4px;
}

.label {
  font-size: 14px;
  font-weight: 500;
}

.error {
  color: var(--p-red-500);
  font-size: 14px;
}
</style>
