<template>
  <span v-if="!agents.length" class="empty">—</span>
  <span
    v-else
    ref="list"
    class="agent-list"
    :class="layout"
    :style="layout === 'row' ? { maxWidth: width + 'px' } : undefined"
  >
    <span v-for="agent in agents.slice(0, visibleCount)" :key="agent.id" class="item">
      <AgentName :agent="agent" :to="linkTo?.(agent)" />
      <span v-if="harness && agent.harness" class="harness">{{ agent.harness }}</span>
    </span>
    <span v-if="hiddenNames.length" class="more" :title="hiddenNames.join(', ')">
      +{{ hiddenNames.length }}
    </span>
  </span>
</template>

<script setup lang="ts">
import { computed, useTemplateRef } from 'vue'
import { useElementSize } from '@vueuse/core'
import type { RouteLocationRaw } from 'vue-router'
import type { ListedAgent } from '@/lib/api/agents/interfaces'
import AgentName from './AgentName.vue'

const props = withDefaults(
  defineProps<{
    agents: ListedAgent[]
    // Method syntax: a link function typed for full agents fits too.
    linkTo?(agent: ListedAgent): RouteLocationRaw
    layout?: 'row' | 'column'
    harness?: boolean
    width?: number
  }>(),
  { layout: 'row', width: 340 },
)

const list = useTemplateRef<HTMLElement>('list')
const { width: measuredWidth } = useElementSize(list)
const avatarAndGap = 26
const itemGap = 12
const counterWidth = 30
const letterWidth = 9

const visibleCount = computed(() => {
  if (props.layout === 'column') return props.agents.length
  const available = Math.min(measuredWidth.value || props.width, props.width)
  let used = 0
  for (const [index, agent] of props.agents.entries()) {
    used += avatarAndGap + agent.name.length * letterWidth
    if (props.harness && agent.harness) used += 8 + agent.harness.length * letterWidth
    // Reserve room for "+N" while there are more agents, keeping at least one name visible.
    const remaining = index < props.agents.length - 1 ? itemGap + counterWidth : 0
    if (index && used + remaining > available) return index
    used += itemGap
  }
  return props.agents.length
})
const hiddenNames = computed(() =>
  props.agents.slice(visibleCount.value).map((agent) => agent.name),
)
</script>

<style scoped>
.agent-list {
  display: flex;
  min-width: 0;
}
.row {
  align-items: center;
  gap: 12px;
  overflow: hidden;
}
.column {
  flex-direction: column;
  align-items: flex-start;
  gap: 8px;
}
.item {
  display: inline-flex;
  align-items: center;
  gap: 8px;
  min-width: 0;
  max-width: 100%;
}
.row .item:has(+ .item) {
  flex-shrink: 0;
}
.harness,
.empty {
  color: var(--p-text-muted-color);
}
.harness {
  white-space: nowrap;
}
.more {
  color: var(--p-tag-primary-color);
  font-size: 12px;
  flex-shrink: 0;
}
</style>
