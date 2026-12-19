<script setup lang="ts">
import { computed, reactive, ref, watch } from 'vue'
import { LuiTabs } from '@luml/lui'
import type { AgentTask } from '@/lib/api/prisma/prisma.interfaces'
import TerminalPanel from './TerminalPanel.vue'

const props = defineProps<{
  tasks: AgentTask[]
}>()

const emit = defineEmits<{
  'update:idleSessions': [sessions: string[]]
}>()

const tabs = computed(() =>
  props.tasks.map((task) => ({ label: task.name, value: task.session_id ?? '' })),
)
const activeTab = ref<string>('')
const idleSessions = reactive(new Set<string>())

function onIdleChange(sessionId: string, idle: boolean) {
  if (idle) {
    idleSessions.add(sessionId)
  } else {
    idleSessions.delete(sessionId)
  }
  emit('update:idleSessions', [...idleSessions])
}

watch(
  () => props.tasks,
  (tasks) => {
    if (tasks.length > 0 && !tasks.some((t) => t.session_id === activeTab.value)) {
      activeTab.value = tasks[0].session_id ?? ''
    }
  },
  { immediate: true },
)
</script>

<template>
  <div v-if="tasks.length > 0" class="terminal-tabs">
    <LuiTabs v-model="activeTab" :items="tabs" aria-label="Terminals">
      <template #default="{ item, active }">
        <TerminalPanel
          v-if="item.value"
          :session-id="item.value"
          :active="active"
          :task-name="item.label"
          @idle-change="(idle: boolean) => onIdleChange(item.value, idle)"
        />
      </template>
    </LuiTabs>
  </div>
  <div v-else class="no-terminals">
    <p>No active terminals</p>
  </div>
</template>

<style scoped>
.terminal-tabs {
  flex: 1;
  display: flex;
  flex-direction: column;
  overflow: hidden;
  background: var(--p-surface-900);
  border-radius: 0 0 8px 0;
}

.terminal-tabs > div,
.terminal-tabs :deep([role='tabpanel']:not([hidden])) {
  flex: 1;
  display: flex;
  flex-direction: column;
  overflow: hidden;
  padding: 0;
}
.no-terminals {
  flex: 1;
  display: flex;
  align-items: center;
  justify-content: center;
  color: var(--p-text-muted-color);
  font-size: 14px;
}
</style>
