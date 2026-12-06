<template>
  <span
    class="agent-status"
    :class="{ compact }"
    :title="compact ? label : undefined"
    :role="compact ? 'img' : undefined"
    :aria-label="compact ? label : undefined"
  >
    <span class="dot" :class="status" aria-hidden="true"></span>
    <span v-if="!compact">{{ label }}</span>
  </span>
</template>

<script setup lang="ts">
import { computed } from 'vue'
import type { AgentStatusValue } from '@/lib/api/agents/interfaces'

const props = defineProps<{ status: AgentStatusValue; compact?: boolean }>()
const labels: Record<AgentStatusValue, string> = {
  online: 'Online',
  offline: 'Offline',
  not_paired: 'Not paired',
  retired: 'Retired',
}
const label = computed(() => labels[props.status])
</script>

<style scoped>
.agent-status {
  display: inline-flex;
  align-items: center;
  gap: 8px;
  white-space: nowrap;
}
.dot {
  width: 20px;
  height: 20px;
  flex: 0 0 auto;
  border-radius: 50%;
  display: grid;
  place-items: center;
  border: 1px solid var(--p-content-border-color);
  background-color: var(--p-content-background);
}
.dot::before {
  content: '';
  width: 12px;
  height: 12px;
  border-radius: 50%;
  background-color: var(--p-text-muted-color);
}
.compact .dot {
  width: 14px;
  height: 14px;
}
.compact .dot::before {
  width: 8px;
  height: 8px;
}
.online {
  border-color: var(--p-toast-success-border-color);
  background-color: var(--p-toast-success-background);
}
.online::before {
  background-color: var(--p-badge-success-background);
  box-shadow: 0 2px 8px 0 rgba(34, 197, 94, 0.5);
}
.offline {
  border-color: var(--p-toast-warn-border-color);
  background-color: var(--p-toast-warn-background);
}
.offline::before {
  background-color: var(--p-badge-warn-background);
  box-shadow: 0 2px 8px 0 rgba(249, 115, 22, 0.5);
}
</style>
