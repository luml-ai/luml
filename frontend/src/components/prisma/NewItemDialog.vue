<script setup lang="ts">
import { ref, computed, watch } from 'vue'
import { LuiDialog, LuiSegmentedControl, LuiButton } from '@luml/lui'
import { Plus, ListTodo, Waypoints } from '@lucide/vue'
import type { AgentRepository, RunCreate, TaskCreate } from '@/lib/api/prisma/prisma.interfaces'
import { api } from '@/lib/api'
import TaskForm from './TaskForm.vue'
import WorkflowForm from './WorkflowForm.vue'
import { getErrorMessage } from '@/helpers/helpers'

type ItemType = 'task' | 'workflow'

const props = defineProps<{
  visible: boolean
  initialType: ItemType
  repositories: AgentRepository[]
}>()

const emit = defineEmits<{
  close: []
  created: []
}>()

const selectedType = ref<ItemType>(props.initialType)
const loading = ref(false)
const error = ref('')
const formRef = ref<InstanceType<typeof TaskForm> | InstanceType<typeof WorkflowForm> | null>(null)

watch(
  () => props.visible,
  (v) => {
    if (v) {
      selectedType.value = props.initialType
      error.value = ''
    }
  },
)

const typeOptions = [
  { label: 'Workflow', value: 'workflow' as const },
  { label: 'Task', value: 'task' as const },
]

const formComponent = computed(() => (selectedType.value === 'task' ? TaskForm : WorkflowForm))

async function onFormSubmit(data: TaskCreate | RunCreate) {
  error.value = ''
  loading.value = true
  try {
    if (selectedType.value === 'task') {
      await api.dataAgent.createTask(data as TaskCreate)
    } else {
      await api.dataAgent.createRun(data as RunCreate)
    }
    emit('created')
  } catch (e: unknown) {
    const label = selectedType.value === 'task' ? 'task' : 'workflow'
    error.value = getErrorMessage(e, `Failed to create ${label}`)
  } finally {
    loading.value = false
  }
}

function onCreateClick() {
  formRef.value?.submit()
}
</script>

<template>
  <LuiDialog
    :visible="visible"
    header="Create new item"
    modal
    :style="{ width: '540px' }"
    @update:visible="!$event && emit('close')"
  >
    <LuiSegmentedControl v-model="selectedType" :options="typeOptions" class="type-select">
      <template #default="{ option }">
        <span class="type-option">
          <component :is="option.value === 'workflow' ? Waypoints : ListTodo" :size="14" />
          {{ option.label }}
        </span>
      </template>
    </LuiSegmentedControl>
    <component
      :is="formComponent"
      ref="formRef"
      :repositories="repositories"
      :loading="loading"
      @submit="onFormSubmit"
    />
    <div v-if="error" class="error">{{ error }}</div>
    <template #footer>
      <LuiButton severity="secondary" @click="emit('close')">
        <span>Cancel</span>
      </LuiButton>
      <LuiButton :loading="loading" @click="onCreateClick">
        <Plus :size="14" />
        <span>Create</span>
      </LuiButton>
    </template>
  </LuiDialog>
</template>

<style scoped>
.type-select {
  margin-bottom: 16px;
}

.type-option {
  display: flex;
  align-items: center;
  gap: 6px;
}

.error {
  color: var(--p-red-500);
  font-size: 14px;
  margin-top: 8px;
}
</style>
