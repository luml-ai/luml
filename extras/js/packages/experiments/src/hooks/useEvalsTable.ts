import { isEvalMedia } from '@/components/evals/evalMedia'
import type { AnnotationSummary } from '@/components/annotations/annotations.interface'
import type { ExpectationColumnData } from '@/components/table/ecpectation-column/interface'
import type { FeedbackColumnData } from '@/components/table/feedback-column/interface'
import type { EvalsInfo, GetEvalsByDatasetParams } from '@/interfaces/interfaces'
import type { SortParams } from '@/components/evals/evals.interface'
import { computed, ref, type ComputedRef, type Ref } from 'vue'
import { useEvalsStore } from '@/store/evals/index'
import { showReadErrorToast } from '@/lib/data/toasts'
import { isSnapshotWorkerTerminated } from '@/providers/snapshot-source/errors'
import { useToast } from '@luml/lui'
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
  models: Ref<string[]> = ref([]),
) => {
  const evalsStore = useEvalsStore()
  const toast = useToast()

  const selectedColumns = ref<string[]>([])
  const sortParams = ref<SortParams>()
  const exportLoading = ref(false)

  const data = computed(() => getViewData(evals.value))

  function getViewData(items: EvalsInfo[], sort?: SortParams): Record<string, unknown>[] {
    if (models.value.length < 2) return items.map(getEvalInfo)
    const groups = new Map<string | number, EvalsInfo[]>()
    const order = new Map(models.value.map((id, index) => [id, index]))
    for (const item of items) {
      const key = item.id || groups.size
      const group = groups.get(key)
      if (group) group.push(item)
      else groups.set(key, [item])
    }
    const ordered = Array.from(groups.values())
    if (sort) {
      // CSV reads each model separately, unlike the already ordered comparison pages.
      const first = models.value[0]
      const score = (group: EvalsInfo[]) =>
        group.find((item) => item.modelId === first)?.scores?.[sort.sortField]
      ordered.sort((left, right) => {
        const a = score(left)
        const b = score(right)
        if (a == null || b == null || a === b) {
          if ((a == null) !== (b == null)) return a == null ? 1 : -1
          return left[0]!.id < right[0]!.id ? -1 : 1
        }
        return (a < b ? -1 : 1) * (sort.sortOrder === 'asc' ? 1 : -1)
      })
    }
    return ordered.flatMap((group) =>
      group
        .sort((a, b) => (order.get(a.modelId) ?? Infinity) - (order.get(b.modelId) ?? Infinity))
        .map(getEvalInfo),
    )
  }

  function getEvalInfo(item: EvalsInfo): Record<string, unknown> {
    return {
      ...prefixKeys(item.inputs, 'inputs'),
      ...prefixKeys(item.outputs, 'outputs'),
      ...prefixKeys(item.refs, 'refs'),
      ...prefixKeys(item.scores, 'scores'),
      ...prefixKeys(item.metadata, 'metadata'),
      ...getFeedbackObject(item.annotations),
      ...getExpectationObject(item.annotations),
      id: item.id || null,
      modelId: item.modelId,
      dataset_id: item.dataset_id,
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
    const sort = sortParams.value
    const params: Omit<GetEvalsByDatasetParams, 'limit'> = {
      dataset_id: datasetId,
      search: search.value,
      sort_by: models.value.length > 1 ? 'created_at' : (sort?.sortField ?? 'created_at'),
      order: sort?.sortOrder ?? 'desc',
      filters: [...filters.value],
    }
    try {
      exportLoading.value = true
      const data = await evalsStore.getProvider.getAllDatasetEvals(params)
      const viewData = getViewData(data, sort)
      const columns = visibleColumns.value
      const formattedData = viewData.map((item) => {
        const row: Record<string, string | number | null> = {}
        for (const key of columns) {
          const value = item[key]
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

  return {
    exportCSV,
    setSelectedColumns,
    selectedColumns,
    data,
    sortParams,
    exportLoading,
  }
}
