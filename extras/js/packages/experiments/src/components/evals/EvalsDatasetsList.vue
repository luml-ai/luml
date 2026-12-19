<template>
  <LuiSkeleton v-if="initialLoading" style="height: 210px; margin-bottom: 20px"></LuiSkeleton>
  <div v-else-if="evalsStore.datasets?.length" class="evals-list">
    <EvalsDataset
      v-for="item of evalsStore.datasets"
      :key="item.params.dataset_id"
      :dataset-id="item.params.dataset_id"
      :data="item.data"
      :models-info="modelsInfo"
      :columns="item.columns"
      @get-next-page="getNextPage(item.params.dataset_id)"
      @filter-change="(filter) => onFilterChange(item.params.dataset_id, filter)"
      @sort="(sortParams) => onSort(item.params.dataset_id, sortParams)"
    ></EvalsDataset>
  </div>
  <div v-else-if="emptyMessage" class="empty-message">{{ emptyMessage }}</div>
</template>

<script setup lang="ts">
import type { DatasetListProps, FilterInterface, SortParams } from './evals.interface'
import { computed, onBeforeUnmount, onMounted, onUnmounted, ref, watch } from 'vue'
import { useEvalsStore } from '../../store/evals'
import { COMPARISON_LIMIT } from '../../store/evals/evals.data'
import { showReadErrorToast } from '@/lib/data/toasts'
import { useToast, LuiSkeleton } from '@luml/lui'
import EvalsDataset from './EvalsDataset.vue'

const props = defineProps<DatasetListProps>()

const evalsStore = useEvalsStore()
const toast = useToast()

const initialLoading = ref(true)

const isComparison = computed(() => Object.keys(props.modelsInfo).length > 1)

// The store outlives this view: a read that ends after it closed leaves the store alone.
let closed = false
// Reads share the provider's page cursors, so a sort or filter change waits for the read
// in flight instead of being dropped.
const pendingReloads = new Set<string>()
// A table asks for its next page only when its scrolled range changes, so that request
// waits for the read in flight too.
const pendingNextPages = new Set<string>()
// Kept next pages that ran a reload in their place. If the rows are still not current after
// it, the reload failed: the page is dropped and only a new request retries.
const reloadedForNextPage = new Set<string>()

async function getNextPage(datasetId: string, reset: boolean = false, fromTable: boolean = true) {
  // The loading flag belongs to the read in flight; a refused request must not clear it.
  if (evalsStore.loading) {
    if (reset) pendingReloads.add(datasetId)
    else pendingNextPages.add(datasetId)
    return
  }
  if (!reset && !evalsStore.isDatasetCurrent(datasetId)) {
    if (!fromTable && reloadedForNextPage.delete(datasetId)) return
    // The rows are for older parameters: reload first, then read the kept next page.
    reloadedForNextPage.add(datasetId)
    pendingNextPages.add(datasetId)
    reset = true
  } else if (!reset) {
    // This read answers any request kept before it.
    pendingNextPages.delete(datasetId)
    reloadedForNextPage.delete(datasetId)
  }
  try {
    evalsStore.setLoading(true)
    await evalsStore.getNextDatasetPage(datasetId, reset)
  } catch (error: unknown) {
    const messageText = error instanceof Error ? error.message : 'Failed to load evals dataset'
    showReadErrorToast(toast, error, messageText)
  } finally {
    if (!closed) evalsStore.setLoading(false)
  }
}

async function init() {
  try {
    initialLoading.value = true
    evalsStore.setLoading(true)
    await evalsStore.initDatasets(isComparison.value ? COMPARISON_LIMIT : undefined)
  } catch (error: unknown) {
    const messageText = error instanceof Error ? error.message : 'Failed to load evals datasets'
    showReadErrorToast(toast, error, messageText)
  } finally {
    if (!closed) evalsStore.setLoading(false)
    initialLoading.value = false
  }
}

watch(
  () => evalsStore.loading,
  (loading) => {
    if (loading || closed) return
    const [reloadId] = pendingReloads
    if (reloadId !== undefined) {
      pendingReloads.delete(reloadId)
      getNextPage(reloadId, true)
      return
    }
    // A dropped page starts no read, so the next kept page must not wait for one.
    for (const nextPageId of [...pendingNextPages]) {
      pendingNextPages.delete(nextPageId)
      getNextPage(nextPageId, false, false)
      if (evalsStore.loading) return
    }
  },
)

function onFilterChange(datasetId: string, filter: FilterInterface) {
  const dataset = evalsStore.datasets?.find((item) => item.params.dataset_id === datasetId)
  if (!dataset) return
  dataset.params.search = filter.search
  dataset.params.filters = filter.filters
  getNextPage(datasetId, true)
}

function onSort(datasetId: string, sortParams: SortParams) {
  const dataset = evalsStore.datasets?.find((item) => item.params.dataset_id === datasetId)
  if (!dataset) return
  dataset.params.sort_by = sortParams.sortField
  dataset.params.order = sortParams.sortOrder
  getNextPage(datasetId, true)
}

onMounted(init)

onBeforeUnmount(() => {
  closed = true
})

onUnmounted(() => {
  evalsStore.reset()
  // A reset provider is dropped with its cursors: nothing is left to release.
  if (evalsStore.hasProvider) {
    evalsStore.getProvider.resetEvalsDatasetsRequestParams().catch(() => undefined)
  }
})
</script>

<style scoped>
.evals-list {
  display: flex;
  flex-direction: column;
  gap: 20px;
}

.empty-message {
  font-size: 16px;
  color: var(--p-form-field-float-label-color);
  text-align: center;
  padding: 20px;
  flex: 1 1 auto;
  display: flex;
  align-items: center;
  justify-content: center;
}
</style>
