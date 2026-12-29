<template>
  <div class="scroll" :class="{ compact }" role="table">
    <div class="grid" :style="{ '--columns': columns.length }">
      <div class="row heading" role="row">
        <div
          v-for="column in columns"
          :key="column"
          role="columnheader"
          :aria-label="heading?.(column) ?? column"
        >
          <slot name="heading" :column="column">{{ heading?.(column) ?? column }}</slot>
        </div>
      </div>
      <LuiVirtualList :items="rows" :item-size="compact ? 31 : 45" role="rowgroup">
        <template #item="{ item, index }">
          <div class="row" role="row" :class="{ striped: compact && index % 2 }">
            <div v-for="column in columns" :key="column" role="cell">
              <slot name="cell" :value="item[column]">{{ item[column] }}</slot>
            </div>
          </div>
        </template>
      </LuiVirtualList>
    </div>
  </div>
</template>

<script setup lang="ts">
import { LuiVirtualList } from '@luml/lui'

defineProps<{
  columns: string[]
  rows: Record<string, unknown>[]
  compact?: boolean
  heading?: (column: string) => string
}>()
</script>

<style scoped>
.scroll {
  overflow-x: auto;
  height: 100%;
  color: var(--p-datatable-row-color);
  --column-width: 281px;
}

.compact {
  --column-width: 13rem;
  font-size: 14px;
}

.grid {
  min-width: calc(var(--columns) * var(--column-width));
  height: 100%;
  display: flex;
  flex-direction: column;
}

.row {
  display: grid;
  grid-template-columns: repeat(var(--columns), minmax(0, 1fr));
  height: 100%;
  border-bottom: 1px solid var(--p-datatable-body-cell-border-color);
}

.heading {
  height: auto;
  flex: none;
  background: var(--p-datatable-header-cell-background);
  color: var(--p-datatable-header-cell-color);
  font-weight: var(--p-datatable-column-title-font-weight);
}

.striped {
  background: var(--p-datatable-row-striped-background);
}

.row > div {
  padding: 12px 16px;
  white-space: nowrap;
  text-overflow: ellipsis;
  overflow: hidden;
}

.compact .row > div {
  padding: 6px 8px;
}

.row > div + div {
  border-left: 1px solid var(--p-datatable-body-cell-border-color);
}
</style>
