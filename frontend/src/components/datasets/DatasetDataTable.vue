<template>
  <div v-if="datasetsStore.tableColumns.length" class="table-container">
    <PreviewRows
      :key="pageKey"
      aria-label="Dataset"
      :aria-busy="datasetsStore.loading"
      class="table"
      :columns="datasetsStore.tableColumns"
      :rows="datasetsStore.tableRows"
    >
      <template #cell="{ value }">
        <DatasetDataTableCell :value="value" />
      </template>
    </PreviewRows>
    <div v-if="datasetsStore.loading" class="loading">
      <LuiProgressSpinner width="40" height="40" />
    </div>
    <div class="pagination">
      <span>Show {{ firstRecord }}-{{ lastRecord }} of {{ totalRecords }}</span>
      <LuiPaginator
        :first="first"
        :rows="datasetsStore.rowsPerPage"
        :total-records="totalRecords"
        @page="datasetsStore.setCurrentPage($event.page)"
      />
    </div>
  </div>
</template>

<script setup lang="ts">
import { LuiPaginator, LuiProgressSpinner } from '@luml/lui'
import { computed, ref, watch } from 'vue'
import { useDatasetsStore } from '@/stores/datasets'
import PreviewRows from '@/components/table-view/PreviewRows.vue'
import DatasetDataTableCell from './DatasetDataTableCell.vue'

const datasetsStore = useDatasetsStore()
// Remount the virtual list at the top after each successful chunk load.
const pageKey = ref(0)
watch(
  () => datasetsStore.tableRows,
  () => {
    pageKey.value++
  },
)
const first = computed(() => (datasetsStore.currentPage ?? 0) * datasetsStore.rowsPerPage)
const totalRecords = computed(() => datasetsStore.selectedSplit?.num_rows ?? 0)
const firstRecord = computed(() => (totalRecords.value ? first.value + 1 : 0))
const lastRecord = computed(() =>
  Math.min(first.value + datasetsStore.rowsPerPage, totalRecords.value),
)
</script>

<style scoped>
.table-container {
  position: relative;
}

.table {
  height: calc(100vh - 535px);
}

.loading {
  position: absolute;
  inset: 0;
  display: grid;
  place-items: center;
  background-color: var(--p-mask-background);
}

.pagination {
  padding-top: 12px;
  display: flex;
  align-items: center;
  justify-content: flex-end;
  flex-wrap: wrap;
}
</style>
