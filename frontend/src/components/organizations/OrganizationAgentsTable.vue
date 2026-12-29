<template>
  <section class="agents" aria-labelledby="agents-heading">
    <h3 id="agents-heading">
      Agents<span v-if="agents"> ({{ active.length }})</span>
    </h3>
    <p v-if="hint" class="hint">{{ hint }}</p>
    <div class="card">
      <table>
        <colgroup>
          <col />
          <col class="level" />
          <col class="status" />
          <col class="date" />
          <col class="actions" />
        </colgroup>
        <thead>
          <tr>
            <th>Agent</th>
            <th>Level</th>
            <th>Status</th>
            <th>Date added</th>
            <th></th>
          </tr>
        </thead>
        <tbody>
          <tr v-if="!agents">
            <td colspan="5" role="status">{{ error || 'Loading agents…' }}</td>
          </tr>
          <tr v-else-if="!active.length">
            <td colspan="5" class="empty">No agents yet.</td>
          </tr>
          <tr v-for="agent in active" :key="agent.id">
            <td><AgentName :agent="agent" :to="agentProfilePath(agent)" harness /></td>
            <td class="level-cell"><AgentLevel :agent="agent" /></td>
            <td><AgentStatus :status="agent.status" /></td>
            <td>{{ new Date(agent.created_at).toLocaleDateString() }}</td>
            <td class="action">
              <LuiButton
                v-if="canPair && agent.status === 'not_paired'"
                label="Continue pairing"
                variant="text"
                size="small"
                :disabled="readOnly"
                @click="emit('pair', agent)"
              />
            </td>
          </tr>
          <tr v-if="retired.length">
            <td colspan="5">
              <LuiButton
                variant="text"
                severity="secondary"
                size="small"
                :aria-expanded="expanded"
                @click="expanded = !expanded"
              >
                <component :is="expanded ? ChevronDown : ChevronRight" :size="14" />
                Retired ({{ retired.length }})
              </LuiButton>
            </td>
          </tr>
          <template v-if="expanded">
            <tr v-for="agent in retired" :key="agent.id">
              <td><AgentName :agent="agent" :to="agentProfilePath(agent)" harness /></td>
              <td class="level-cell"><AgentLevel :agent="agent" /></td>
              <td></td>
              <td>{{ new Date(agent.created_at).toLocaleDateString() }}</td>
              <td></td>
            </tr>
          </template>
        </tbody>
      </table>
    </div>
  </section>
</template>

<script setup lang="ts">
import { computed, ref } from 'vue'
import { LuiButton } from '@luml/lui'
import { ChevronDown, ChevronRight } from '@lucide/vue'
import AgentLevel from '@/components/agents/AgentLevel.vue'
import AgentName from '@/components/agents/AgentName.vue'
import AgentStatus from '@/components/agents/AgentStatus.vue'
import type { OrganizationAgent } from '@/lib/api/agents/interfaces'
import { agentProfilePath } from '@/router/agentProfile'

const props = defineProps<{
  agents: OrganizationAgent[] | null
  hint?: string
  error?: string
  canPair: boolean
  readOnly: boolean
}>()
const emit = defineEmits<{ pair: [agent: OrganizationAgent] }>()
const expanded = ref(false)
const active = computed(() => props.agents?.filter((agent) => agent.status !== 'retired') ?? [])
const retired = computed(() => props.agents?.filter((agent) => agent.status === 'retired') ?? [])
</script>

<style scoped>
.agents {
  margin-top: 32px;
}
h3 {
  font-weight: 500;
  font-size: 20px;
}
.hint {
  color: var(--p-text-muted-color);
  font-size: 12px;
  margin-top: 4px;
}
.card {
  container-type: inline-size;
  overflow-x: auto;
  margin-top: 12px;
  padding: 16px;
  background: var(--p-card-background);
  border: 1px solid var(--p-content-border-color);
  border-radius: 8px;
  box-shadow: var(--card-shadow);
}
table {
  border-collapse: collapse;
  table-layout: fixed;
  width: max(100%, 640px);
}
.level {
  width: 280px;
}
.status {
  width: 180px;
}
.date {
  width: 180px;
}
.actions {
  width: 140px;
}
/* Narrower columns keep the Agent column readable in the narrow Members block. */
@container (max-width: 960px) {
  .level {
    width: 160px;
  }
  .status {
    width: 120px;
  }
  .date {
    width: 110px;
  }
  .actions {
    width: 130px;
  }
}
th {
  font-weight: 500;
  text-align: left;
  padding: 10px 0;
  border-bottom: 1px solid var(--p-divider-border-color);
}
td {
  vertical-align: middle;
  padding-top: 8px;
}
tbody tr:first-child td {
  padding-top: 12px;
}
.action {
  text-align: right;
}
.level-cell {
  padding-right: 12px;
}
.agents :deep(.agent-name) {
  vertical-align: middle;
}
.agents :deep(.name) {
  color: var(--p-primary-color);
}
.empty {
  color: var(--p-text-muted-color);
}
</style>
