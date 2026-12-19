<template>
  <div class="toolbar">
    <div>
      <h2 v-if="showTitle" class="title">Dynamic Metrics</h2>
    </div>
    <div class="toolbar-body">
      <LuiInput
        :model-value="filter"
        size="small"
        placeholder="Filter metrics"
        data-testid="metric-filter"
        @update:model-value="onFilterChange"
      >
        <template #suffix><Search :size="12" color="var(--p-iconfield-icon-color)" /></template>
      </LuiInput>
      <LuiPaginator
        :rows="limit"
        :first="first"
        :totalRecords="total"
        :alwaysShow="false"
        @page="onPageChange"
      ></LuiPaginator>
    </div>
  </div>
</template>

<script setup lang="ts">
import type { PageState } from '@luml/lui'
import { LuiInput, LuiPaginator } from '@luml/lui'
import { Search } from '@lucide/vue'

type Props = {
  limit: number
  total: number
  first: number
  filter: string
  showTitle: boolean
}

type Emits = {
  pageChange: [PageState]
  filterChange: [string]
}

defineProps<Props>()
const emits = defineEmits<Emits>()

function onPageChange(event: PageState) {
  emits('pageChange', event)
}

function onFilterChange(value: string | null | undefined) {
  emits('filterChange', value ?? '')
}
</script>

<style scoped>
.toolbar {
  display: flex;
  justify-content: space-between;
  align-items: center;
  gap: 12px;
}

.toolbar-body {
  display: flex;
  align-items: center;
  gap: 12px;
}
</style>
