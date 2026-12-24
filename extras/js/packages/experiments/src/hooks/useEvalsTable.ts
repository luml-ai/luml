import { isEvalMedia } from '@/components/evals/evalMedia'
import type { AnnotationSummary } from '@/components/annotations/annotations.interface'
import type { SortParams } from '@/components/evals/evals.interface'
import type { ExpectationColumnData } from '@/components/table/ecpectation-column/interface'
import type { FeedbackColumnData } from '@/components/table/feedback-column/interface'
import type { EvalsInfo, GetEvalsByDatasetParams } from '@/interfaces/interfaces'
import type { DataTableSortEvent } from 'primevue'
import { computed, ref, type ComputedRef, type Ref } from 'vue'
import { useEvalsStore } from '@/store/evals/index'
import { showReadErrorToast } from '@/lib/primevue/data/toasts'
import { isSnapshotWorkerTerminated } from '@/providers/snapshot-source/errors'
import { useToast } from 'primevue'
import { getErrorMessage } from '@/helpers/helpers'
import { downloadFileFromBlob } from '@/helpers/files'
import { from } from 'arquero'
import { tableCellToString } from '@/helpers/texts'

export const useEvalsTable = (
  evals: ComputedRef<EvalsInfo[]>,
  search: Readonly<Ref<string>>,
  datasetId: string,
  visibleColumns: Ref<string[]>,
  filters: Ref<string[]>,
) => {
  const evalsStore = useEvalsStore()
  const toast = useToast()

  const selectedColumns = ref<string[]>([])
  const sortParams = ref<SortParams>({
    sortField: 'created_at',
    sortOrder: 'desc',
  })
  const exportLoading = ref(false)

  const data = computed(() => getViewData(evals.value))

  function hasRealId(item: EvalsInfo) {
    return item.id != null && item.id !== ''
  }

  function getViewData(evals: EvalsInfo[]) {
    const groups = new Map<string, EvalsInfo[]>()
    for (const item of evals) {
      const key = hasRealId(item) ? String(item.id) : ''
      const bucket = groups.get(key)
      if (bucket) {
        bucket.push(item)
      } else {
        groups.set(key, [item])
      }
    }
    const flat = Array.from(groups.values()).flat()
    return flat.map((item, idx) => {
      const prev = flat[idx - 1]
      const next = flat[idx + 1]
      const isFirstInGroup = !hasRealId(item) || !prev || prev.id !== item.id
      const hasNextInGroup = hasRealId(item) && !!next && next.id === item.id
      return getEvalInfo(item, idx, isFirstInGroup, hasNextInGroup)
    })
  }

  function getEvalInfo(
    item: EvalsInfo,
    idx: number,
    isFirstInGroup: boolean,
    hasNextInGroup: boolean,
  ) {
    const feedbackObject = getFeedbackObject(item.annotations)
    const expectationObject = getExpectationObject(item.annotations)

    const id = hasRealId(item) ? item.id : `__no_id_${idx}`
    const rowKey = `${String(id)}::${item.modelId || ''}::${idx}`

    return {
      ...prefixKeys(item.inputs, 'inputs'),
      ...prefixKeys(item.outputs, 'outputs'),
      ...prefixKeys(item.refs, 'refs'),
      ...prefixKeys(item.scores, 'scores'),
      ...prefixKeys(item.metadata, 'metadata'),
      ...feedbackObject,
      ...expectationObject,
      id,
      modelId: item.modelId,
      dataset_id: item.dataset_id,
      __rowKey: rowKey,
      __isFirstInGroup: isFirstInGroup,
      __hasNextInGroup: hasNextInGroup,
    }
  }

  function prefixKeys(record: Record<string, unknown> | undefined | null, prefix: string) {
    if (!record) return {}
    const result: Record<string, unknown> = {}
    for (const [key, value] of Object.entries(record)) {
      result[`${prefix}.${key}`] = value
    }
    return result
  }

  function getFeedbackObject(summary: AnnotationSummary | null) {
    if (!summary) return {}
    return summary.feedback.reduce(
      (acc, item) => {
        acc[item.name + ' (feedback)'] = {
          isFeedbackColumn: true,
          positiveCount: item.counts['true'] ?? 0,
          negativeCount: item.counts['false'] ?? 0,
        }
        return acc
      },
      {} as Record<string, FeedbackColumnData & { isFeedbackColumn: true }>,
    )
  }

  function getExpectationObject(summary: AnnotationSummary | null) {
    if (!summary) return {}
    return summary.expectations.reduce(
      (acc, item) => {
        acc[item.name + ' (expectation)'] = {
          isExpectationColumn: true,
          total: item.total,
          positive: item.positive,
          negative: item.negative,
          value: item.value,
        }
        return acc
      },
      {} as Record<string, ExpectationColumnData & { isExpectationColumn: true }>,
    )
  }

  async function exportCSV() {
    const params = JSON.parse(
      JSON.stringify({
        dataset_id: datasetId,
        search: search.value,
        sort_by: sortParams.value.sortField,
        order: sortParams.value.sortOrder,
        filters: filters.value,
      }),
    )
    try {
      exportLoading.value = true
      const data = await evalsStore.getProvider.getAllDatasetEvals(params)
      const viewData = getViewData(data)
      const columns = visibleColumns.value
      const formattedData = viewData.map((item) => {
        const row: Record<string, string | number | null> = {}
        for (const key of columns) {
          const value = (item as Record<string, unknown>)[key]
          row[key] = isEvalMedia(value, key) ? 'media content' : tableCellToString(value)
        }
        return row
      })
      const table = from(formattedData, columns)
      const csv = table.toCSV()
      const blob = new Blob([csv], { type: 'text/csv' })
      downloadFileFromBlob(blob, `${datasetId}.csv`)
    } catch (error) {
      if (!isSnapshotWorkerTerminated(error)) console.error(error)
      showReadErrorToast(toast, error, getErrorMessage(error, 'Failed to export CSV'))
    } finally {
      exportLoading.value = false
    }
  }

  function setSelectedColumns(columns: string[]) {
    selectedColumns.value = columns
  }

  function onSort(event: DataTableSortEvent) {
    const { sortField, sortOrder } = event
    sortParams.value = {
      sortField: sortField as GetEvalsByDatasetParams['sort_by'],
      sortOrder: sortOrder === 1 ? 'asc' : 'desc',
    }
  }

  return {
    exportCSV,
    setSelectedColumns,
    selectedColumns,
    data,
    sortParams,
    onSort,
    exportLoading,
  }
}
