<template>
  <div class="experiment-list">
    <div role="table" class="rows" :style="{ minWidth, '--columns': '40px ' + columns }">
      <div role="row" class="heading">
        <div role="columnheader" class="selection">
          <LuiCheckbox
            aria-label="Select all rows"
            :disabled="!rows.length"
            :model-value="allSelected"
            @update:model-value="emit('select', allSelected ? [] : rows)"
          />
        </div>
        <slot name="header" />
      </div>
      <LuiVirtualList
        :items="rows"
        :item-size="64"
        :item-key="(row) => row.id"
        lazy
        @lazy-load="emit('lazyLoad', $event)"
      >
        <template #item="{ item, index }">
          <div
            role="row"
            tabindex="0"
            class="row"
            :class="{ striped: index % 2, selected: selectedIds.has(item.id) }"
            @click="emit('open', item)"
            @keydown.enter.self="emit('open', item)"
          >
            <div role="cell" class="selection" @click.stop>
              <LuiCheckbox
                :aria-label="'Select ' + item.name"
                :model-value="selectedIds.has(item.id)"
                @update:model-value="toggle(item)"
              />
            </div>
            <slot name="row" :row="item" />
          </div>
        </template>
        <template #empty>
          <div class="flex items-center justify-center h-full max-w-[calc(100vw-40px)]">
            <LuiProgressSpinner v-if="loading" class="size-8" />
            <template v-else>{{ empty }}</template>
          </div>
        </template>
      </LuiVirtualList>
    </div>
  </div>
</template>

<script setup lang="ts" generic="T extends { id: string; name: string }">
import { LuiCheckbox, LuiProgressSpinner, LuiVirtualList, type VirtualListRange } from '@luml/lui'
import { computed } from 'vue'

const props = defineProps<{
  rows: T[]
  selected: T[]
  columns: string
  minWidth: string
  loading: boolean
  empty: string
}>()
const emit = defineEmits<{
  open: [row: T]
  select: [rows: T[]]
  lazyLoad: [range: VirtualListRange]
}>()

const selectedIds = computed(() => new Set(props.selected.map((row) => row.id)))
const allSelected = computed(
  () => props.rows.length > 0 && props.rows.every((row) => selectedIds.value.has(row.id)),
)

function toggle(row: T): void {
  emit(
    'select',
    selectedIds.value.has(row.id)
      ? props.selected.filter((item) => item.id !== row.id)
      : [...props.selected, row],
  )
}
</script>

<style scoped>
.experiment-list {
  position: relative;
  overflow-x: auto;
}
.rows {
  position: absolute;
  inset: 0;
  display: flex;
  flex-direction: column;
}
.heading,
.row {
  contain: paint;
  display: grid;
  grid-template-columns: var(--columns);
  align-items: center;
  border-bottom: 1px solid var(--p-datatable-body-cell-border-color);
}
.heading {
  flex: none;
  height: 43px;
  font-weight: var(--p-datatable-column-title-font-weight);
  color: var(--p-datatable-header-cell-color);
  background: var(--p-datatable-header-cell-background);
}
.selection,
:slotted([role='cell']),
:slotted([role='columnheader']) {
  padding-inline: 1rem;
  min-width: 0;
}
:slotted([role='columnheader']) {
  background: var(--p-datatable-header-cell-background);
}
.row .selection {
  padding-top: 0.25rem;
}
.selection {
  display: flex;
  height: 100%;
  align-items: center;
  padding-right: 0;
}
.row {
  will-change: transform;
  background: var(--p-card-background);
  height: 100%;
  cursor: pointer;
}
.striped {
  background: var(--p-datatable-row-striped-background);
}
.selected {
  color: var(--p-datatable-row-selected-color);
  background: var(--p-datatable-row-selected-background);
}
</style>
