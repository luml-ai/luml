<template>
  <section class="block">
    <div class="toolbar">
      <h2>{{ title }} ({{ rows.length }})</h2>
      <span v-if="note" class="muted">{{ note }}</span>
      <LuiButton v-else-if="addLabel" severity="secondary" @click="emit('add')">
        {{ addLabel }} <Plus :size="14" />
      </LuiButton>
    </div>
    <div
      class="simple-table"
      role="table"
      :aria-label="title"
      :style="{ '--actions-width': `${actionsWidth}px` }"
    >
      <div class="simple-table__header" role="rowgroup">
        <div class="simple-table__row" role="row">
          <div role="columnheader">Name</div>
          <div role="columnheader">{{ dateLabel }}</div>
          <div role="columnheader" aria-label="Actions"></div>
        </div>
      </div>
      <div class="simple-table__rows" role="rowgroup">
        <div v-if="!rows.length" class="simple-table__placeholder" role="row">
          <span role="cell">{{ emptyText }}</span>
        </div>
        <div v-for="row in rows" :key="row.id" class="simple-table__row" role="row">
          <div role="cell" class="name">{{ row.name }}</div>
          <div role="cell">{{ new Date(row.created_at).toLocaleDateString() }}</div>
          <div role="cell" class="actions"><slot name="actions" :row="row" /></div>
        </div>
      </div>
    </div>
  </section>
</template>

<script setup lang="ts" generic="Row extends { id: string; name: string; created_at: string }">
import { LuiButton } from '@luml/lui'
import { Plus } from '@lucide/vue'

defineProps<{
  title: string
  rows: Row[]
  dateLabel: string
  emptyText: string
  /** Shown in place of the add button. */
  note?: string
  /** The add button; none when nothing can be added. */
  addLabel?: string
  /** Kept the same whatever the rights, so the columns line up across the profiles. */
  actionsWidth: number
}>()
defineSlots<{ actions(props: { row: Row }): unknown }>()
const emit = defineEmits<{ add: [] }>()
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
  grid-template-columns: minmax(0, 1fr) 120px var(--actions-width);
}
.name {
  overflow: hidden;
  text-overflow: ellipsis;
  white-space: nowrap;
}
.actions {
  display: flex;
  justify-content: flex-end;
}
@media (max-width: 600px) {
  .simple-table__row {
    grid-template-columns: minmax(0, 1fr) auto var(--actions-width);
    gap: 8px;
  }
}
</style>
