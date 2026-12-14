<script setup lang="ts">
import { computed, ref } from 'vue'
import { LuiDialog, LuiInput, LuiButton, LuiFieldError } from '@luml/lui'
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
const nameTouched = ref(false)
const pathTouched = ref(false)
const nameError = computed(() =>
  nameTouched.value && !name.value.trim() ? 'Name is required' : '',
)
const pathError = computed(() =>
  pathTouched.value && !path.value.trim() ? 'Repository path is required' : '',
)

function onPickerFocusOut(event: FocusEvent): void {
  if (!(event.currentTarget as HTMLElement).contains(event.relatedTarget as Node | null)) {
    pathTouched.value = true
  }
}

function resetValidation(): void {
  nameTouched.value = false
  pathTouched.value = false
  error.value = ''
}

async function submit(): Promise<void> {
  error.value = ''
  nameTouched.value = true
  pathTouched.value = true
  if (nameError.value || pathError.value) return
  try {
    await api.dataAgent.createRepository({ name: name.value.trim(), path: path.value })
    resetValidation()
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
    @after-hide="resetValidation"
  >
    <div class="form">
      <div class="field">
        <label class="label">Name</label>
        <LuiInput
          v-model="name"
          placeholder="my-repo"
          class="w-full"
          :invalid="!!nameError"
          @blur="nameTouched = true"
        />
        <LuiFieldError :message="nameError" />
      </div>
      <div class="field">
        <label class="label">Repository Path</label>
        <FolderPicker v-model="path" :invalid="!!pathError" @focusout="onPickerFocusOut" />
        <LuiFieldError :message="pathError" />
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
