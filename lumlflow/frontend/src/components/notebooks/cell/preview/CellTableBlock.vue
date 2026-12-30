<template>
  <div ref="root" class="flex flex-col gap-2" :class="{ 'flex-1': fill }">
    <DataTable
      :value="rows"
      scrollable
      :scroll-height="fill ? 'flex' : `${315 + scrollbarHeight}px`"
      :class="{ 'flex-1 min-h-32 [contain:size]': fill }"
      :pt="fill ? { tableContainer: { style: { maxHeight: 'none' } } } : undefined"
      class="cell-table"
      size="small"
    >
      <Column v-for="column in block.columns" :key="column" :field="column" :header="column">
        <template #body="{ data, index }">
          <div
            class="cell-value"
            :title="data[column]"
            @mouseenter="expandPreview(index, data[column])"
          >
            {{ data[column] }}
          </div>
        </template>
      </Column>
    </DataTable>
    <div class="table-footer">
      <p class="text-sm text-muted-color">{{ shownRows }} of {{ block.total_rows }} rows</p>
      <Button
        v-if="canLoadMore"
        label="Show more rows"
        size="small"
        variant="text"
        :loading="isLoadingMore"
        @click="loadRows(false)"
      />
    </div>
  </div>
</template>

<script setup lang="ts">
import type { CellTableBlockProps } from './preview.interface'
import { useResizeObserver } from '@vueuse/core'
import { Button, Column, DataTable } from 'primevue'
import { computed, ref, shallowRef, watch } from 'vue'
import { useToast } from 'primevue/usetoast'
import { errorToast } from '@/toasts'
import { useFlowStore } from '@/store/flow'

// The preview carries the first rows only; the rest come from `asset.page`.
const PAGE_ROWS = 100

const props = defineProps<CellTableBlockProps>()

const flowStore = useFlowStore()
const toast = useToast()

const root = ref<HTMLElement>()
const container = computed(() =>
  root.value?.querySelector<HTMLElement>('.p-datatable-table-container'),
)
const scrollbarHeight = ref(0)

const previewRows = shallowRef(props.block.rows)
const loadingPreview = ref(false)
const extraRows = ref<CellTableBlockProps['block']['rows']>([])
const isLoadingMore = ref(false)
let pauseAutoLoad = false

watch(
  () => props.block,
  (block) => {
    previewRows.value = block.rows
    extraRows.value = []
    pauseAutoLoad = false
  },
)

const allRows = computed(() => [...previewRows.value, ...extraRows.value])
const shownRows = computed(() => allRows.value.length)
const canLoadMore = computed(
  () => !!props.slug && !!props.output && shownRows.value < props.block.total_rows,
)

function measureTable() {
  const el = container.value
  if (!el || !el.clientHeight) return
  if (!props.fill) {
    scrollbarHeight.value = el.offsetHeight - el.clientHeight
  } else if (!pauseAutoLoad && canLoadMore.value && el.scrollHeight <= el.clientHeight) {
    void loadRows(false)
  }
}

// Check again after each page renders, even if the viewport itself didn't grow.
watch([shownRows, () => props.fill], measureTable, { flush: 'post' })
useResizeObserver(
  () => [container.value, container.value?.querySelector('table')],
  () => requestAnimationFrame(measureTable),
)

function formatValue(value: unknown): string {
  if (value == null) return ''
  return typeof value === 'object' ? JSON.stringify(value) : String(value)
}

const rows = computed(() =>
  allRows.value.map((row) =>
    Object.fromEntries(
      props.block.columns.map((column, index) => [column, formatValue(row[index])]),
    ),
  ),
)

// Stored previews clip long strings with an ellipsis. Pages carry the full text.
// Fetch the head only on demand so opening a notebook doesn't start the kernel.
function expandPreview(index: number, value: string) {
  if (
    index < props.block.rows.length &&
    previewRows.value === props.block.rows &&
    value.endsWith('…')
  ) {
    void loadRows(true)
  }
}

async function loadRows(preview: boolean) {
  const { slug, output, block } = props
  const loading = preview ? loadingPreview : isLoadingMore
  if (!slug || !output || loading.value) return
  loading.value = true
  try {
    const { page } = await flowStore.fetchAssetPage(
      slug,
      output,
      preview ? 0 : shownRows.value,
      preview ? block.rows.length : PAGE_ROWS,
    )
    if (block !== props.block || slug !== props.slug || output !== props.output) return
    // Columns are matched by name: a page may order them differently.
    const order = block.columns.map((column) => page.columns.indexOf(column))
    const loaded = page.rows.map((row) => order.map((index) => row[index] ?? null))
    if (preview) {
      if (loaded.length === block.rows.length) previewRows.value = loaded
    } else {
      // Stop on an empty page or failure. Show more rows can retry explicitly.
      pauseAutoLoad = loaded.length === 0
      extraRows.value.push(...loaded)
    }
  } catch (error) {
    if (block !== props.block || slug !== props.slug || output !== props.output) return
    if (!preview) pauseAutoLoad = true
    toast.add(
      errorToast(error, preview ? 'Failed to load full values' : 'Failed to load more rows'),
    )
  } finally {
    loading.value = false
  }
}
</script>

<style scoped>
@reference "@/assets/css/index.css";

/* The scroll area includes the sticky 33px header and six 47px rows. */
.cell-table :deep(th) {
  height: 33px;
  padding: 0 0.5rem;
}
.cell-table :deep(.p-datatable-column-title) {
  max-width: 20rem;
  overflow: hidden;
  text-overflow: ellipsis;
  white-space: nowrap;
}
.cell-table :deep(td) {
  padding: 0.375rem 0.5rem;
  vertical-align: middle;
  height: 47px;
}
.cell-value {
  display: -webkit-box;
  -webkit-box-orient: vertical;
  -webkit-line-clamp: 2;
  line-clamp: 2;
  overflow: hidden;
  width: max-content;
  max-width: 20rem;
  height: 2.5rem;
  line-height: 1.25rem;
  overflow-wrap: break-word;
}
.table-footer {
  @apply flex items-center justify-between gap-2;
}
</style>
