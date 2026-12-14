<template>
  <div class="table-card">
    <slot name="header" />
    <div v-if="columns" class="table-content" :aria-busy="loading">
      <div class="scroll">
        <table :style="{ minWidth: `${minWidth}px` }" :aria-label="label">
          <thead>
            <tr>
              <th
                v-for="column in columns"
                :key="column.label"
                scope="col"
                :style="{ width: `${column.width}px` }"
                :class="{ numeric: column.numeric }"
                :aria-sort="sortDirection(column.field)"
              >
                <button v-if="column.field" type="button" @click="toggleSort(column.field)">
                  <span>{{ column.label }}</span>
                  <span aria-hidden="true">
                    <component
                      :is="sort.order === 1 ? ArrowUp : ArrowDown"
                      v-if="sort?.field === column.field"
                    />
                    <svg v-else viewBox="0 0 14 14" fill="currentColor">
                      <g v-for="angle in [0, 180]" :key="angle" :transform="`rotate(${angle} 7 7)`">
                        <path
                          d="M.65 2.457 2.908.199c.262-.262.696-.262.958 0l2.258 2.258c.262.262.262.695 0 .957s-.696.262-.958 0L3.387 1.635 1.608 3.414c-.262.262-.696.262-.958 0s-.262-.695 0-.957Z"
                        />
                        <path
                          d="M2.71.677C2.71.307 3.017 0 3.387 0s.678.307.678.677v12.646c0 .37-.308.677-.678.677s-.677-.307-.677-.677Z"
                        />
                      </g>
                    </svg>
                  </span>
                </button>
                <span v-else>{{ column.label }}</span>
              </th>
            </tr>
          </thead>
          <slot />
        </table>
      </div>
      <slot name="footer" />
      <div v-if="loading" class="loading">
        <LuiProgressSpinner class="spinner" />
      </div>
    </div>
    <slot v-else />
  </div>
</template>

<script setup lang="ts" generic="Field extends string">
import { computed } from 'vue'
import { ArrowDown, ArrowUp } from '@lucide/vue'
import { LuiProgressSpinner } from '@luml/lui'
import type { TableColumn, TableSort } from '@/utils/table'

const props = defineProps<{
  label?: string
  columns?: readonly TableColumn<Field>[]
  sort?: TableSort<Field>
  loading?: boolean
}>()

const emit = defineEmits<{ sort: [sort: TableSort<Field>] }>()
const minWidth = computed(() => props.columns?.reduce((sum, column) => sum + column.width, 0))

function sortDirection(field?: Field): 'ascending' | 'descending' | 'none' | undefined {
  if (!field) return
  if (props.sort?.field !== field) return 'none'
  return props.sort.order === 1 ? 'ascending' : 'descending'
}

function toggleSort(field: Field): void {
  const descending = props.sort?.field === field && props.sort.order === 1
  emit('sort', { field, order: descending ? -1 : 1 })
}
</script>

<style scoped>
.table-card {
  --p-paginator-background: transparent;
  padding: 12px 12px 16px;
  border: 1px solid var(--p-content-border-color);
  border-radius: var(--p-card-border-radius);
  background: var(--p-card-background);
}

.table-content {
  position: relative;
}

.scroll {
  overflow: auto;
}

table {
  width: 100%;
  table-layout: fixed;
  border-spacing: 0;
  color: var(--p-datatable-row-color);
}

thead {
  position: sticky;
  top: 0;
  z-index: 1;
}

th {
  text-align: start;
  background: var(--p-datatable-header-cell-background);
  color: var(--p-datatable-header-cell-color);
  border-bottom: 1px solid var(--p-datatable-header-cell-border-color);
}

th > span,
th button {
  display: flex;
  align-items: center;
  gap: var(--p-datatable-header-cell-gap);
  width: 100%;
  padding: 0.75rem 1rem;
  color: inherit;
  font: inherit;
}

th button {
  cursor: pointer;
}

th > span,
th button span:first-child {
  font-weight: var(--p-datatable-column-title-font-weight);
}

th svg {
  width: var(--p-datatable-sort-icon-size);
  height: var(--p-datatable-sort-icon-size);
  vertical-align: middle;
}

th[aria-sort='none'] svg {
  color: var(--p-datatable-sort-icon-color);
}

th[aria-sort='none']:hover {
  background: var(--p-datatable-header-cell-hover-background);
  color: var(--p-datatable-header-cell-hover-color);
}

th[aria-sort='none']:hover svg {
  color: var(--p-datatable-sort-icon-hover-color);
}

th[aria-sort]:not([aria-sort='none']) {
  background: var(--p-datatable-header-cell-selected-background);
  color: var(--p-datatable-header-cell-selected-color);
}

th button:focus-visible {
  outline: var(--p-datatable-header-cell-focus-ring-width) solid
    var(--p-datatable-header-cell-focus-ring-color);
  outline-offset: var(--p-datatable-header-cell-focus-ring-offset);
}

table :deep(td) {
  padding: 0.75rem 1rem;
  border-bottom: 1px solid var(--p-datatable-body-cell-border-color);
}

table :deep(.numeric) {
  text-align: right;
}

th.numeric button {
  justify-content: flex-end;
}

.loading {
  position: absolute;
  inset: 0;
  z-index: 2;
  display: grid;
  place-items: center;
  background: var(--p-mask-background);
}

.spinner {
  width: var(--p-datatable-loading-icon-size);
  height: var(--p-datatable-loading-icon-size);
}
</style>
