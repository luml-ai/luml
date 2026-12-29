<template>
  <div class="toolbar">
    <div class="left">
      <LuiInput
        v-model="searchModel"
        placeholder="Search traces"
        size="small"
        fluid
        class="search-input"
      >
        <template #prefix><Search :size="12" color="var(--p-iconfield-icon-color)" /></template>
      </LuiInput>
    </div>
    <div class="right">
      <TableFilter
        :fields="visibleTypedColumns"
        :async-validate-callback="asyncValidateCallback"
        :count="filtersCount"
        @apply="filterChange"
        @open="loadFilterKeys"
      />
      <LuiColumnPicker
        :button-icon="Bolt"
        :columns="columns"
        size="small"
        :selected-columns="selectedColumns"
        @edit="(data) => $emit('edit', data)"
      ></LuiColumnPicker>
      <LuiButton
        severity="secondary"
        variant="outlined"
        size="small"
        :loading="exportLoading"
        @click="$emit('export')"
      >
        <span>Export CSV</span>
        <Download :size="14"></Download>
      </LuiButton>
    </div>
  </div>
</template>

<script setup lang="ts">
import type { ToolbarEmits, ToolbarProps } from './traces.interface'
import type { FilterItem } from '../table/filter/filter.interface'
import type { TypedColumnInfo } from '@/interfaces/interfaces'
import { computed } from 'vue'
import { LuiButton, LuiColumnPicker, LuiInput, useToast } from '@luml/lui'
import { Bolt, Download, Search } from '@lucide/vue'
import { useTraceStore } from '@/store/trace'
import TableFilter from '../table/filter/TableFilter.vue'
import { useEvalsStore } from '@/store/evals'
import { showReadErrorToast } from '@/lib/data/toasts'
import { getErrorMessage } from '@/helpers/helpers'

const toast = useToast()
const evalStore = useEvalsStore()
const traceStore = useTraceStore()

defineProps<ToolbarProps>()
const emit = defineEmits<ToolbarEmits>()

const searchModel = defineModel<string>('search', { default: '' })

const visibleTypedColumns = computed<TypedColumnInfo[]>(() => {
  return [
    { name: 'state', type: 'string' },
    { name: 'evals', type: 'string' },
    { name: 'execution_time', type: 'number' },
    { name: 'span_count', type: 'number' },
    { name: 'created_at', type: 'string' },
    ...traceStore.typedColumnsList,
  ]
})

const filtersCount = computed(() => {
  return traceStore.requestParams.filters.length
})

async function asyncValidateCallback(filters: FilterItem[]) {
  const filtersStrings = createFiltersString(filters)
  const results = await evalStore.getProvider.validateTracesFilter(filtersStrings)
  return results
}

async function loadFilterKeys() {
  try {
    await traceStore.getTypedColumns()
  } catch (error) {
    showReadErrorToast(toast, error, getErrorMessage(error))
  }
}

function filterChange(filters: FilterItem[]) {
  const filtersStrings = createFiltersString(filters)
  emit('filters-change', filtersStrings)
}

function createFiltersString(filters: FilterItem[]) {
  return filters.map((filter) => `${filter.field} ${filter.operator} ${filter.value}`)
}
</script>

<style scoped>
.toolbar {
  padding: 0 0 12px;
  display: flex;
  justify-content: space-between;
  gap: 20px;
}

.left {
  flex: 1 1;
}

.right {
  --p-button-label-font-weight: 400;
  display: flex;
  gap: 8px;
  justify-content: flex-end;
}

.search-input {
  max-width: 280px;
  gap: 10px;
  padding-inline-start: 8px;
}
</style>
