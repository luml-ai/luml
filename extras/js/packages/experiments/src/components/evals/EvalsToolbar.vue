<template>
  <div class="toolbar">
    <div class="left">
      <LuiInput
        v-model="searchModel"
        placeholder="Search evals"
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
        :count="usedFiltersCount"
        @apply="filterChange"
      />
      <LuiColumnPicker
        :button-icon="Bolt"
        :columns="columns"
        size="small"
        :selected-columns="selectedColumns"
        :disabled-columns="['id']"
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
import type { ToolbarEmits, ToolbarProps } from './evals.interface'
import type { FilterItem } from '../table/filter/filter.interface'
import { LuiButton, LuiColumnPicker, LuiInput } from '@luml/lui'
import { Bolt, Download, Search } from '@lucide/vue'
import { computed } from 'vue'
import { useEvalsStore } from '@/store/evals'
import TableFilter from '../table/filter/TableFilter.vue'

const evalStore = useEvalsStore()

const props = defineProps<ToolbarProps>()
const emit = defineEmits<ToolbarEmits>()

const searchModel = defineModel<string>('search', { default: '' })

const visibleTypedColumns = computed(() => {
  return props.typedColumns
})

const usedFiltersCount = computed(() => {
  return props.datasetId ? evalStore.getDatasetFilters(props.datasetId).length : 0
})

async function asyncValidateCallback(filters: FilterItem[]) {
  const filtersStrings = createFiltersString(filters)
  const results = await evalStore.getProvider.validateEvalsFilter(filtersStrings)
  return results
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
  padding: 12px 0;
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
