<template>
  <LuiSelect
    multiple
    :id="inputId"
    :model-value="modelValue"
    :options="options"
    placeholder="Select agents"
    searchable
    fluid
    @update:model-value="emit('update:modelValue', $event as string[])"
  >
    <template #selection>
      <AgentList :agents="selected" :width="320" class="selected" />
    </template>
    <template #option="{ option }">
      <span class="agent-option">
        <AgentName :agent="byId.get(String(option.value))!" />
        <span class="muted">{{ byId.get(String(option.value))!.harness }}</span>
        <AgentLevel
          v-if="byId.get(String(option.value))!.level !== 'organization'"
          :agent="byId.get(String(option.value))!"
          class="level"
        />
      </span>
    </template>
  </LuiSelect>
</template>

<script setup lang="ts">
import { computed } from 'vue'
import { LuiSelect } from '@luml/lui'
import type { OrganizationAgent } from '@/lib/api/agents/interfaces'
import AgentList from '@/components/agents/AgentList.vue'
import AgentName from '@/components/agents/AgentName.vue'
import AgentLevel from '@/components/agents/AgentLevel.vue'

const props = defineProps<{ inputId: string; agents: OrganizationAgent[]; modelValue: string[] }>()
const emit = defineEmits<{ 'update:modelValue': [value: string[]] }>()

const options = computed(() =>
  props.agents.map((agent) => ({ label: agent.name, value: agent.id })),
)
const byId = computed(() => new Map(props.agents.map((agent) => [agent.id, agent])))
const selected = computed(() => props.agents.filter((agent) => props.modelValue.includes(agent.id)))
</script>

<style scoped>
.agent-option {
  display: flex;
  align-items: center;
  gap: 8px;
  min-width: 0;
  width: 100%;
}
.selected {
  min-width: 0;
  flex: 1 1 60%;
}
.muted {
  color: var(--p-text-muted-color);
}
.level {
  margin-left: auto;
  padding-left: 16px;
  font-size: 12px;
}
</style>
