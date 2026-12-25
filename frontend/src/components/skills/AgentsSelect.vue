<template>
  <MultiSelect
    :input-id="inputId"
    :model-value="modelValue"
    :options="agents"
    option-label="name"
    option-value="id"
    placeholder="Select agents"
    filter
    fluid
    @update:model-value="emit('update:modelValue', $event)"
  >
    <template #value="{ placeholder }">
      <AgentList v-if="selected.length" :agents="selected" :width="320" class="selected" />
      <span v-else class="placeholder">{{ placeholder }}</span>
    </template>
    <template #option="{ option }: { option: OrganizationAgent }">
      <span class="agent-option">
        <AgentName :agent="option" />
        <span class="muted">{{ option.harness }}</span>
        <AgentLevel v-if="option.level !== 'organization'" :agent="option" class="level" />
      </span>
    </template>
  </MultiSelect>
</template>

<script setup lang="ts">
import { computed } from 'vue'
import { MultiSelect } from 'primevue'
import type { OrganizationAgent } from '@/lib/api/agents/interfaces'
import AgentList from '@/components/agents/AgentList.vue'
import AgentName from '@/components/agents/AgentName.vue'
import AgentLevel from '@/components/agents/AgentLevel.vue'

const props = defineProps<{ inputId: string; agents: OrganizationAgent[]; modelValue: string[] }>()
const emit = defineEmits<{ 'update:modelValue': [value: string[]] }>()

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
  width: 100%;
}
.placeholder {
  color: var(--p-multiselect-placeholder-color);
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
