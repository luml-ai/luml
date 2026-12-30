<template>
  <LumlflowCard class="experiment-wrapper">
    <ExperimentToolbar
      :selected-count="selectedIds?.length ?? 0"
      :columns="allColumns"
      :hidden-columns="hiddenColumns ?? []"
      :hidden-columns-count="hiddenColumnsCount"
      :edit-columns-open="editColumnsOpen"
      :search="search"
      :search-error="searchError"
    />
    <ExperimentTable
      :experiments="experiments"
      :dynamic-metrics="dynamicMetrics"
      :visible-columns="visibleColumns"
      :selected-ids="selectedIds"
    />
  </LumlflowCard>
</template>

<script setup lang="ts">
import { computed } from 'vue'
import LumlflowCard from '@/ui/LumlflowCard.vue'
import ExperimentToolbar from '@/blocks/ExperimentTable/ExperimentToolbar.vue'
import ExperimentTable from './ExperimentTable.vue'
import { CONSTANTS_COLUMNS, type Experiment } from '@/blocks/ExperimentTable/experiments'

type Props = {
  experiments: Experiment[]
  dynamicMetrics: string[]
  /** Columns switched off in "Edit columns"; the app shows all fixed columns and the first 20 metrics. */
  hiddenColumns?: string[]
  selectedIds?: string[]
  search?: string
  searchError?: string
  editColumnsOpen?: boolean
}

const props = defineProps<Props>()

const allColumns = computed(() => [...CONSTANTS_COLUMNS, ...props.dynamicMetrics])

const visibleColumns = computed(() =>
  [...CONSTANTS_COLUMNS, ...props.dynamicMetrics.slice(0, 20)].filter(
    (column) => !props.hiddenColumns?.includes(column),
  ),
)

const hiddenColumnsCount = computed(
  () => CONSTANTS_COLUMNS.length + props.dynamicMetrics.length - visibleColumns.value.length,
)
</script>

<style scoped>
/* Lumlflow inherits Tailwind's preflight line height. */
.experiment-wrapper {
  line-height: 1.5;
}
</style>
