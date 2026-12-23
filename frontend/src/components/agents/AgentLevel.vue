<template>
  <span class="agent-level" :title="owner ? `${label} ${owner}` : undefined">
    <span>{{ label }}</span>
    <template v-if="owner">
      {{ ' ' }}
      <span class="owner">{{ owner }}</span>
    </template>
  </span>
</template>

<script setup lang="ts">
import { computed } from 'vue'
import { AGENT_LEVEL_LABELS, type OrganizationAgent } from '@/lib/api/agents/interfaces'

const props = defineProps<{ agent: Pick<OrganizationAgent, 'level' | 'owner_name'> }>()
const label = computed(() => AGENT_LEVEL_LABELS[props.agent.level])
const owner = computed(() => (props.agent.level === 'organization' ? '' : props.agent.owner_name))
</script>

<style scoped>
.agent-level {
  display: inline-block;
  max-width: 100%;
  overflow: hidden;
  text-overflow: ellipsis;
  white-space: nowrap;
  vertical-align: bottom;
}
.owner {
  color: var(--p-text-muted-color);
}
</style>
