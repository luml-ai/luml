<template>
  <section class="block">
    <div class="toolbar">
      <h2>{{ title }} ({{ skills.length }})</h2>
      <span v-if="note" class="muted">{{ note }}</span>
      <LuiButton v-else-if="canAdd" severity="secondary" @click="emit('add')">
        Add skill <Plus :size="14" />
      </LuiButton>
    </div>
    <div class="simple-table" role="table" :aria-label="title">
      <div class="simple-table__header" role="rowgroup">
        <div class="simple-table__row" role="row">
          <div role="columnheader">Name</div>
          <div role="columnheader">Version</div>
          <div role="columnheader">Added</div>
          <div role="columnheader" aria-label="Actions"></div>
        </div>
      </div>
      <div class="simple-table__rows" role="rowgroup">
        <div v-if="!skills.length" class="simple-table__placeholder" role="row">
          <span role="cell">{{ emptyText }}</span>
        </div>
        <div v-for="skill in skills" :key="skill.skill_id" class="simple-table__row" role="row">
          <div role="cell" class="name">
            <RouterLink v-if="linkTo(skill)" :to="linkTo(skill)!">{{ skill.name }}</RouterLink>
            <span v-else>{{ skill.name }}</span>
          </div>
          <div role="cell">
            <SkillVersionLabel :follows="skill.stage_name" :version="skill.version" />
          </div>
          <div role="cell">{{ new Date(skill.created_at).toLocaleDateString() }}</div>
          <div role="cell" class="actions">
            <template v-if="manageable">
              <LuiButton
                v-tooltip.top="'Skill version'"
                severity="secondary"
                variant="text"
                aria-label="Skill version"
                @click="emit('edit', skill)"
              >
                <template #icon><Bolt :size="14" /></template>
              </LuiButton>
              <LuiButton
                v-tooltip.top="removeLabel"
                severity="secondary"
                variant="text"
                :aria-label="removeLabel"
                @click="emit('remove', skill)"
              >
                <template #icon><component :is="removeIcon" :size="14" /></template>
              </LuiButton>
            </template>
          </div>
        </div>
      </div>
    </div>
  </section>
</template>

<script setup lang="ts">
import type { Component } from 'vue'
import type { RouteLocationRaw } from 'vue-router'
import { LuiButton } from '@luml/lui'
import { Bolt, Plus } from '@lucide/vue'
import type { AgentSkill } from '@/lib/api/organization-skills/interfaces'
import SkillVersionLabel from '@/components/skills/SkillVersionLabel.vue'

defineProps<{
  title: string
  skills: AgentSkill[]
  emptyText: string
  /** Shown in place of Add skill. */
  note?: string
  canAdd: boolean
  manageable: boolean
  removeLabel: string
  removeIcon: Component
  linkTo(skill: AgentSkill): RouteLocationRaw | null
}>()
const emit = defineEmits<{ add: []; edit: [skill: AgentSkill]; remove: [skill: AgentSkill] }>()
</script>

<style scoped>
.block + .block {
  margin-top: 32px;
}
.toolbar {
  display: flex;
  flex-wrap: wrap;
  gap: 8px 24px;
  align-items: center;
  justify-content: space-between;
  margin-bottom: 12px;
  min-height: 38px;
}
.toolbar h2 {
  font-size: 20px;
  font-weight: 500;
}
.muted {
  font-size: 14px;
  color: var(--p-text-muted-color);
}
.simple-table__row {
  grid-template-columns: minmax(0, 1fr) 180px 120px 70px;
}
.name {
  overflow: hidden;
  text-overflow: ellipsis;
  white-space: nowrap;
}
.name a {
  color: var(--p-primary-color);
  text-decoration: none;
}
.actions {
  display: flex;
  justify-content: flex-end;
}
@media (max-width: 600px) {
  .simple-table__row {
    grid-template-columns: minmax(0, 1fr) auto auto 70px;
    gap: 8px;
  }
}
</style>
