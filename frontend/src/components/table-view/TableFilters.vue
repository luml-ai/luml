<template>
  <LuiPopover v-model:open="isPopoverOpen" aria-label="Filter">
    <template #trigger>
      <LuiButton class="trigger" severity="secondary" variant="outlined" aria-label="Filter">
        <span class="button-label">Filter</span>
        <Filter :size="14" />
        <LuiBadge v-if="filters.length" :value="filters.length" class="count" />
      </LuiButton>
    </template>
    <div class="popover-wrapper" :style="{ width: '39.9rem' }">
      <div class="filters-list">
        <div v-for="filter in currentFilters" :key="filter.id" class="filter-item">
          <LuiSelect placeholder="Column" :options="columnSelectOptions" v-model="filter.column" />
          <LuiSelect
            placeholder="Operator"
            :options="
              getFilterTypeSelectOptions(filter.column).map((value) => ({ label: value, value }))
            "
            v-model="filter.filterType"
          />
          <LuiInput
            class="input"
            placeholder="Value"
            :model-value="filter.parameter"
            @update:model-value="filter.parameter = String($event ?? '')"
            :type="getInputType(filter.column)"
          />
          <LuiButton
            v-if="currentFilters.length > 1"
            severity="secondary"
            variant="outlined"
            @click="deleteFilter(filter.id)"
          >
            <template #icon>
              <Trash2 width="14" height="14" />
            </template>
          </LuiButton>
        </div>
      </div>
      <div class="divider" />
      <div class="popover-footer">
        <LuiButton label="Add filter" variant="text" @click="addMoreFilter">
          <template #icon>
            <Plus width="14" height="14" />
          </template>
        </LuiButton>
        <div class="popover-footer-buttons">
          <LuiButton label="Clear" severity="secondary" variant="outlined" @click="clear" />
          <LuiButton label="Apply" severity="secondary" @click="apply" />
        </div>
      </div>
    </div>
  </LuiPopover>
</template>

<script setup lang="ts">
import { LuiBadge, LuiButton, LuiInput, LuiPopover, LuiSelect } from '@luml/lui'
import type { ColumnType } from '@/hooks/useDataTable'
import { computed, ref } from 'vue'
import { FilterType, type FilterItem } from '@/lib/data-table/interfaces'
import { Filter, Plus, Trash2 } from '@lucide/vue'

export type FilterDataItem = {
  name: string
  type: 'number' | 'string'
}

type Props = {
  data: FilterDataItem[]
  filters: FilterItem[]
  columnTypes: Record<string, ColumnType>
}

type Emits = {
  (event: 'apply', filters: FilterItem[]): void
}

const props = defineProps<Props>()
const emit = defineEmits<Emits>()
const isPopoverOpen = ref(false)
const currentFilters = ref<FilterItem[]>(getCurrentFilters())

const columnSelectOptions = computed(() => {
  const filterAcc = props.filters.reduce((acc, filter) => {
    if (!acc.includes(filter.column)) acc.push(filter.column)
    return acc
  }, [] as string[])
  props.data.forEach((item) => {
    if (!filterAcc.includes(item.name)) filterAcc.push(item.name)
  })

  return filterAcc.map((value) => ({ label: value, value }))
})
const getFilterTypeSelectOptions = computed(() => (column: string) => {
  const columnType = props.columnTypes[column]
  switch (columnType) {
    case undefined:
      return []
    case 'number':
      return [
        FilterType.Equals,
        FilterType.NotEquals,
        FilterType.LessThan,
        FilterType.LessThanOrEqualTo,
        FilterType.GreaterThan,
        FilterType.GreaterThanOrEqualTo,
      ]
    default:
      return [FilterType.Equals, FilterType.NotEquals]
  }
})
const getInputType = computed(() => (column: string) => {
  const columnType = props.data.find((item) => item.name === column)?.type
  switch (columnType) {
    case 'number':
      return 'number'
    default:
      return 'text'
  }
})

function getCurrentFilters() {
  return props.filters.length
    ? JSON.parse(JSON.stringify(props.filters))
    : [
        {
          id: 1,
          column: '',
          filterType: FilterType.Equals,
          parameter: '',
        },
      ]
}
function deleteFilter(id: number) {
  currentFilters.value = currentFilters.value.filter((filter) => filter.id !== id)
}
function addMoreFilter() {
  currentFilters.value.push({
    id: (currentFilters.value.at(-1)?.id ?? 0) + 1,
    column: '',
    filterType: FilterType.Equals,
    parameter: '',
  })
}
function clear() {
  currentFilters.value = [
    {
      id: 1,
      column: '',
      filterType: FilterType.Equals,
      parameter: '',
    },
  ]
  emit('apply', [])
  isPopoverOpen.value = false
}
function apply() {
  const availableFilters = currentFilters.value.filter(
    (filter) => filter.column && filter.filterType && filter.parameter !== '',
  )
  emit('apply', JSON.parse(JSON.stringify(availableFilters)))
  isPopoverOpen.value = false
}
</script>

<style scoped>
.trigger {
  position: relative;
}
.trigger .count {
  position: absolute;
  top: 0;
  right: 0;
  transform: translate(50%, -50%);
}
.divider {
  margin: 1rem 0;
}
.popover-wrapper {
  padding: 1.5rem;
  width: 639px;
  max-width: calc(100vw - 24px);
}

.popover-footer {
  display: flex;
  align-items: center;
  justify-content: space-between;
}

.popover-footer-buttons {
  display: flex;
  gap: 12px;
}

.filters-list {
  display: flex;
  flex-direction: column;
  gap: 1rem;
}

.filter-item {
  display: grid;
  grid-template-columns: repeat(3, 1fr) 35px;
  gap: 0.5rem;
}

.input {
  width: 100%;
}

@media (max-width: 768px) {
  .button-label {
    display: none;
  }
  .popover-wrapper {
    padding: 0;
    padding-top: 8px;
  }
  .filter-item {
    grid-template-columns: 35px 1fr 1fr 35px;
  }
  .filter-item:not(:last-child) {
    padding-bottom: 15px;
    border-bottom: 1px solid var(--p-divider-border-color);
  }
  .filter-item > *:nth-child(1) {
    grid-column: span 2;
  }
  .filter-item > *:nth-child(2) {
    grid-column: span 2;
  }
  .filter-item > *:nth-child(3) {
    grid-column: span 3;
  }
}
</style>
