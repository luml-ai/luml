<template>
  <div class="table-preview">
    <div v-if="error" class="error">{{ error }}</div>

    <LuiSkeleton v-else-if="loading" height="calc(100vh - 500px)" />

    <template
      v-else-if="tableData && (tableData.rows.length || (binaryTable && tableData.headers.length))"
    >
      <LuiTable :name="fileName" :columns="columns" :rows="pageRows" :pinned-columns="0">
        <template #empty>No data to display</template>
      </LuiTable>
      <div class="pagination">
        <LuiPaginator
          v-model:first="first"
          :rows="pageSize"
          :total-records="tableData.rows.length"
        />
        <LuiSelect
          v-model="pageSize"
          aria-label="Rows per page"
          :options="pageSizes"
          class="page-size"
        />
      </div>
    </template>

    <div v-else class="empty">No data to display</div>

    <div v-if="footer" class="row-count">{{ footer }}</div>
  </div>
</template>

<script setup lang="ts">
import type { TablePreviewProps } from '../../interfaces/interfaces'
import { computed, ref, toDisplayString, toRef, watch } from 'vue'
import { useTablePreview } from '../../hooks/useTable'
import { getFileExtension } from '../../utils/fileTypes'
import { LuiPaginator, LuiSelect, LuiSkeleton, LuiTable } from '@luml/lui'

const props = defineProps<TablePreviewProps>()
const binaryTable = computed(() => ['arrow', 'parquet'].includes(getFileExtension(props.fileName)))
const { tableData, error, loading } = useTablePreview({
  contentBlob: toRef(() => props.contentBlob),
  fileName: toRef(() => props.fileName),
  parquetFile: toRef(() => props.parquetFile),
  totalRows: toRef(() => props.totalRows),
  truncated: toRef(() => props.contentTruncated),
})

const first = ref(0)
const pageSize = ref(10)
const pageSizes = [10, 20, 50].map((value) => ({ label: String(value), value }))
watch([tableData, pageSize], () => {
  first.value = 0
})
const pageRows = computed(
  () => tableData.value?.rows.slice(first.value, first.value + pageSize.value) ?? [],
)
const columns = computed(() => {
  const table = tableData.value
  if (!table) return []
  return table.headers.map((label, index) => ({
    key: table.positional ? String(index) : label,
    label,
    format: binaryTable.value ? displayCell : toDisplayString,
    text: true,
  }))
})

const footer = computed(() => {
  const table = tableData.value
  if (!table || (!binaryTable.value && props.totalRows === undefined)) return ''
  const shown = table.rows.length.toLocaleString('en-US')
  const total = props.totalRows ?? table.rowsCount
  return total < 0
    ? `Showing first ${shown} rows`
    : `Showing first ${shown} of ${total.toLocaleString('en-US')} rows`
})

function displayCell(value: unknown): string {
  if (value == null) return ''
  if (value instanceof Date) return value.toISOString()
  if (typeof value !== 'object') return String(value)
  return JSON.stringify(value, (_, item) => (typeof item === 'bigint' ? item.toString() : item))
}
</script>

<style scoped>
.table-preview {
  overflow: auto;
  flex: 1;
}

.pagination {
  display: flex;
  justify-content: center;
  align-items: center;
  flex-wrap: wrap;
}

.page-size {
  width: 5rem;
}

.row-count {
  margin-top: 0.5rem;
  color: var(--p-text-muted-color);
  font-size: 0.875rem;
}
</style>
