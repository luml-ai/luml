<template>
  <div class="card" @click="open">
    <div class="header">
      <RouterLink :to="to" class="label" @click.stop>{{ skill.name }}</RouterLink>
      <LuiButton
        v-tooltip.top="'Skill settings'"
        severity="secondary"
        variant="text"
        aria-label="Skill settings"
        @click.stop="emit('settings')"
      >
        <template #icon><Bolt :size="14" /></template>
      </LuiButton>
    </div>
    <div class="info">
      <div class="info-item">
        <History :size="12" />
        <span>{{ getLastUpdateText(skill.updated_at) }}</span>
      </div>
      <div class="info-item">
        <Layers :size="12" />
        <span
          >{{ skill.total_versions }}
          {{ skill.total_versions === 1 ? 'version' : 'versions' }}</span
        >
      </div>
    </div>
    <div v-if="skill.description" class="description">{{ skill.description }}</div>
    <div class="agents" @click.stop>
      <Bot :size="14" class="agents-icon" />
      <AgentList
        v-if="agents.length"
        :agents="agents"
        :link-to="profileLink"
        :width="900"
        class="agent-list"
      />
      <span v-else class="muted">No agents yet</span>
    </div>
  </div>
</template>

<script setup lang="ts">
import { computed } from 'vue'
import { useRouter } from 'vue-router'
import { LuiButton } from '@luml/lui'
import { Bolt, Bot, History, Layers } from '@lucide/vue'
import AgentList from '@/components/agents/AgentList.vue'
import type { ListedAgent, OrganizationAgent } from '@/lib/api/agents/interfaces'
import type { Skill } from '@/lib/api/organization-skills/interfaces'
import { listedAgent } from '@/lib/skills/skill-versions'
import { getLastUpdateText } from '@/helpers/helpers'

const props = defineProps<{
  organizationId: string
  skill: Skill
  organizationAgents: OrganizationAgent[]
}>()
const emit = defineEmits<{ settings: [] }>()
const router = useRouter()

const to = computed(() => ({
  name: 'organization-skill',
  params: { organizationId: props.organizationId, skillId: props.skill.id },
}))
const agents = computed(() =>
  props.skill.agents.map((agent) => listedAgent(agent, props.organizationAgents)),
)

function profileLink(agent: ListedAgent): string {
  return `/organization/${props.organizationId}/agent/${agent.id}`
}

function open(): void {
  void router.push(to.value)
}
</script>

<style scoped>
.card {
  border: 1px solid var(--p-content-border-color);
  background-color: var(--p-card-background);
  box-shadow: var(--card-shadow);
  padding: 6px 16px 12px;
  border-radius: 8px;
  cursor: pointer;
  transition: background-color 0.3s;
}
.card:hover {
  background-color: var(--p-autocomplete-chip-focus-background);
}
.header {
  display: flex;
  align-items: center;
  gap: 8px;
  margin-bottom: 2px;
  min-width: 0;
}
.label {
  flex: 1 1 auto;
  font-weight: 500;
  white-space: nowrap;
  overflow: hidden;
  text-overflow: ellipsis;
  color: inherit;
  text-decoration: none;
}
.info {
  display: flex;
  gap: 12px;
  margin-bottom: 8px;
}
.info-item {
  display: flex;
  align-items: center;
  font-size: 12px;
  gap: 4px;
  color: var(--p-text-muted-color);
}
.description {
  font-size: 12px;
  color: var(--p-text-muted-color);
  overflow: hidden;
  text-overflow: ellipsis;
  white-space: nowrap;
  margin-bottom: 12px;
}
.agents {
  display: flex;
  align-items: center;
  gap: 8px;
  min-width: 0;
  font-size: 14px;
  cursor: default;
}
.agent-list {
  flex: 1 1 auto;
}
.agents-icon {
  flex: 0 0 auto;
  color: var(--p-text-muted-color);
}
.muted {
  color: var(--p-text-muted-color);
}
</style>
