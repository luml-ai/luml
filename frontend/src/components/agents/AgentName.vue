<template>
  <span class="agent-name" :class="{ 'with-harness': harness }">
    <AgentAvatar
      :agent="agent.character"
      :color="agent.color"
      :state="agent.status === 'online' ? 'idle' : 'offline'"
      :size="harness ? 32 : 20"
    />
    <span class="text">
      <component :is="harness ? 'h4' : 'span'" class="name">
        <RouterLink v-if="to" class="link" :to="to">{{ agent.name }}</RouterLink>
        <template v-else>{{ agent.name }}</template>
      </component>
      <span v-if="harness" class="harness">{{ agent.harness }}</span>
    </span>
  </span>
</template>

<script setup lang="ts">
import { RouterLink, type RouteLocationRaw } from 'vue-router'
import type { OrganizationAgent } from '@/lib/api/agents/interfaces'
import AgentAvatar from './AgentAvatar.vue'

defineProps<{
  agent: Pick<OrganizationAgent, 'name' | 'character' | 'color' | 'status' | 'harness'>
  harness?: boolean
  to?: RouteLocationRaw
}>()
</script>

<style scoped>
.agent-name {
  display: inline-flex;
  align-items: center;
  gap: 6px;
  min-width: 0;
  max-width: 100%;
}
.with-harness {
  gap: 8px;
}
.text {
  display: flex;
  flex-direction: column;
  min-width: 0;
}
.name,
.harness {
  overflow: hidden;
  text-overflow: ellipsis;
  white-space: nowrap;
}
.link {
  color: var(--p-primary-color);
  text-decoration: none;
}
.harness {
  font-size: 12px;
  color: var(--p-text-muted-color);
}
.harness:empty::before {
  content: '\00a0';
}
</style>
