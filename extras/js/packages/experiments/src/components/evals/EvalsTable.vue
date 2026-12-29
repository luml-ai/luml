<template>
  <EvalsToolbar
    v-model:search="searchModel"
    :dataset-id="datasetId"
    :columns="allColumns"
    :selected-columns="selectedColumns"
    :export-loading="exportLoading"
    :typed-columns="typedColumns"
    @edit="setSelectedColumns"
    @export="exportCSV"
    @filters-change="emit('filters-change', $event)"
  />
  <LuiTable
    class="evals-table"
    :name="`Evals: ${datasetId}`"
    :rows="tableData"
    :columns="columns"
    :group-by="isComparison ? 'id' : undefined"
    :pinned-columns="columns[1]?.key === 'modelId' ? 2 : 1"
    :sort="sortParams && { key: 'scores.' + sortParams.sortField, direction: sortParams.sortOrder }"
    :loading="evalsStore.loading"
    :has-more="data.length >= pageSize"
    @sort="onSort"
    @load-more="emit('get-next-page')"
  >
    <template #empty>No evals found...</template>
    <template #group="{ label }">
      <button
        v-if="label.startsWith('feedback')"
        class="feedback-toggle"
        :aria-expanded="showFeedback"
        @click="showFeedback = !showFeedback"
      >
        <Smile :size="16" />
        {{ label }}
        <component :is="showFeedback ? ChevronUp : ChevronDown" :size="16" />
      </button>
      <template v-else>
        <component v-if="icons[label]" :is="icons[label]" :size="16" class="icon" />
        {{ label }}
      </template>
    </template>
    <template v-if="showFeedback && hasFeedback" #subheader="{ column }">
      <FeedbackSubheader
        v-if="column.group?.startsWith('feedback')"
        :annotation-name="column.key"
        :feedback="annotationsSummary.feedback"
      />
    </template>
    <template #cell="{ row, column, text }">
      <template v-if="column.key === 'id'">
        <button v-if="text" class="id-cell" @click.stop="showTraces(row)" @dblclick.stop>
          {{ text }}
        </button>
      </template>
      <ModelIdColumn v-else-if="column.key === 'modelId'" :data="modelsInfo[String(row.modelId)]" />
      <FeedbackColumn
        v-else-if="column.group?.startsWith('feedback')"
        :data="row[column.key] as FeedbackColumnProps['data']"
      />
      <ExpectationColumn
        v-else-if="column.group?.startsWith('expectation')"
        :data="row[column.key] as ExpectationColumnProps['data']"
        inline
      />
      <MediaTile
        v-else-if="isEvalMedia(row[column.key], column.key)"
        :model-id="String(row.modelId)"
        :name="String(row.id ?? '')"
        :label="column.key"
        :kind="(row[column.key] as EvalMedia)._media.kind"
        :path="(row[column.key] as EvalMedia)._media.file_path"
        @click.stop
        @dblclick.stop
      />
      <template v-else>{{ text || '-' }}</template>
    </template>
  </LuiTable>
</template>

<script setup lang="ts">
import { computed, ref } from 'vue'
import { LuiTable, type TableColumn, type TableRow, type TableSort } from '@luml/lui'
import { ChevronDown, ChevronUp, Smile, type LucideIcon } from '@lucide/vue'
import type { TableEmits, TableProps } from './evals.interface'
import type { ExpectationColumnProps } from '../table/ecpectation-column/interface'
import type { FeedbackColumnProps } from '../table/feedback-column/interface'
import { useEvalsStore } from '../../store/evals'
import { COMPARISON_LIMIT, INITIAL_PARAMS } from '@/store/evals/evals.data'
import { useEvalsTable } from '@/hooks/useEvalsTable'
import { COLUMNS_ICONS, COLUMNS_TITLES_MAP } from '@/constants/tables'
import { tableCellToString, valueToString } from '@/helpers/texts'
import MediaTile from '../dynamic-metrics/MediaTile.vue'
import { isEvalMedia, type EvalMedia } from './evalMedia'
import EvalsToolbar from './EvalsToolbar.vue'
import FeedbackSubheader from './FeedbackSubheader.vue'
import ModelIdColumn from '../table/model-id-column/ModelIdColumn.vue'
import FeedbackColumn from '../table/feedback-column/FeedbackColumn.vue'
import ExpectationColumn from '../table/ecpectation-column/ExpectationColumn.vue'

const props = defineProps<TableProps>()
const emit = defineEmits<TableEmits>()
const searchModel = defineModel<string>('search', { default: '' })
const evalsStore = useEvalsStore()
const showFeedback = ref(false)
const modelIds = computed(() => Object.keys(props.modelsInfo))
const isComparison = computed(() => modelIds.value.length > 1)
const pageSize = computed(() => (isComparison.value ? COMPARISON_LIMIT : INITIAL_PARAMS.limit!))
const icons: Record<string, LucideIcon> = { ...COLUMNS_ICONS, references: COLUMNS_ICONS.refs }

const {
  exportCSV,
  exportLoading,
  setSelectedColumns,
  selectedColumns,
  data: tableData,
  sortParams,
} = useEvalsTable(
  computed(() => props.data),
  searchModel,
  props.datasetId,
  computed(() => columns.value.map((column) => column.key)),
  computed(() => props.filters),
  modelIds,
)

const definitions = computed<TableColumn[]>(() => {
  const result: TableColumn[] = [
    { key: 'id', label: COLUMNS_TITLES_MAP.id, span: true, text: false },
  ]
  if (isComparison.value) {
    result.push({
      key: 'modelId',
      label: COLUMNS_TITLES_MAP.modelId,
      extraWidth: 18, // Model color marker and spacing
      widthSamples: Object.values(props.modelsInfo).map((model) => model.name),
      text: false,
      format: (id) => props.modelsInfo[String(id)]?.name ?? '',
    })
  }
  for (const { title, children } of props.columnsTree) {
    const suffix = title.startsWith('feedback')
      ? ' (feedback)'
      : title.startsWith('expectation')
        ? ' (expectation)'
        : ''
    for (const child of new Set(children)) {
      const key = child + suffix
      const first = tableData.value[0]?.[key]
      result.push({
        key,
        minWidth: isEvalMedia(first, key) ? (first._media.kind === 'audio' ? 200 : 128) : undefined,
        label: !suffix && child.startsWith(title + '.') ? child.slice(title.length + 1) : child,
        group: title === 'refs' ? COLUMNS_TITLES_MAP.refs : title,
        sortable: title === 'scores',
        format: (value) => {
          if (isEvalMedia(value, key)) return 'media content'
          return (suffix ? tableCellToString(value) : valueToString(value)) ?? ''
        },
      })
    }
  }
  return result
})
const allColumns = computed(() => definitions.value.map((column) => column.key))
const columns = computed<TableColumn[]>(() => {
  if (!selectedColumns.value.length) return definitions.value
  const selected = new Set(selectedColumns.value)
  return definitions.value.filter((column) => selected.has(column.key))
})
const hasFeedback = computed(() =>
  columns.value.some((column) => column.group?.startsWith('feedback')),
)

function showTraces(row: TableRow): void {
  const models = props.data.filter(
    (item) => item.dataset_id === row.dataset_id && item.id === row.id,
  )
  evalsStore.setCurrentEvalData(models)
}

function onSort(next: TableSort): void {
  sortParams.value = { sortField: next.key.slice('scores.'.length), sortOrder: next.direction }
  emit('sort', sortParams.value)
}
</script>

<style scoped>
.evals-table {
  max-height: 440px;
}
.feedback-toggle,
.id-cell {
  background: transparent;
  border: none;
  padding: 0;
  cursor: pointer;
  font: inherit;
  color: inherit;
}
.feedback-toggle {
  display: inline-flex;
  align-items: center;
  gap: 4px;
}
.icon {
  display: inline-block;
  vertical-align: middle;
  color: var(--p-primary-color);
}
.id-cell {
  text-align: left;
  text-decoration: underline;
  white-space: inherit;
  max-width: 100%;
  overflow: hidden;
  text-overflow: ellipsis;
}
</style>
