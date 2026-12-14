<template>
  <LuiTable
    name="Traces"
    class="traces-table"
    :rows="data"
    :columns="columns"
    :sort="{ key: traceStore.requestParams.sort_by, direction: traceStore.requestParams.order }"
    :loading="traceStore.loading"
    :has-more="data.length >= traceStore.requestParams.limit"
    @sort="onSort"
    @load-more="emit('get-next-page')"
  >
    <template #empty>No traces found...</template>
    <template #group="{ label }">
      <button
        v-if="label.startsWith('feedback')"
        class="feedback-toggle"
        :aria-expanded="showFeedback"
        @click="showFeedback = !showFeedback"
      >
        <Smile :size="16" color="var(--p-primary-color)" />
        {{ label }}
        <component :is="showFeedback ? ChevronUp : ChevronDown" :size="16" />
      </button>
      <template v-else>
        <Target :size="16" color="var(--p-primary-color)" />
        {{ label }}
      </template>
    </template>
    <template v-if="showFeedback && feedback.length" #subheader="{ column }">
      <FeedbackSubheader
        v-if="column.group?.startsWith('feedback')"
        :annotation-name="column.key"
        :feedback="annotationsStore.tracesAnnotationsSummary?.feedback ?? []"
      />
    </template>
    <template #cell="{ row, column, text }">
      <button
        v-if="column.key === 'trace_id'"
        class="link cell"
        @click.stop="showTrace(text)"
        @dblclick.stop
      >
        {{ text }}
      </button>
      <span v-else-if="column.key === 'execution_time'" v-tooltip.top="text">{{ text }}</span>
      <FeedbackColumn
        v-else-if="column.group?.startsWith('feedback')"
        :data="row[column.key] as FeedbackColumnProps['data']"
      />
      <ExpectationColumn
        v-else-if="column.group?.startsWith('expectation')"
        :data="row[column.key] as ExpectationColumnProps['data']"
      />
      <template v-else-if="column.key === 'evals'">
        <div v-if="Array.isArray(row.evals) && row.evals.length" class="evals-container">
          <button class="link cell" @click.stop="showEval(row.evals[0], row.evals)" @dblclick.stop>
            {{ row.evals[0] }}
          </button>
          <span v-if="row.evals.length > 1" class="evals-count">+{{ row.evals.length - 1 }}</span>
        </div>
        <template v-else>-</template>
      </template>
      <template v-else>{{ text }}</template>
    </template>
  </LuiTable>
</template>

<script setup lang="ts">
import { ChevronDown, ChevronUp, Smile, Target } from '@lucide/vue'
import { LuiTable, useToast, vTooltip, type TableColumn, type TableSort } from '@luml/lui'
import type { TableEmits, TableProps } from './traces.interface'
import type { FeedbackColumnProps } from '../table/feedback-column/interface'
import type { ExpectationColumnProps } from '../table/ecpectation-column/interface'
import { computed, onBeforeUnmount, ref } from 'vue'
import { getErrorMessage, getFormattedExecutionTime } from '@/helpers/helpers'
import { tableCellToString } from '@/helpers/texts'
import { SORTED_FIELDS, TRACE_STATE_MAP } from './traces.const'
import { useEvalsStore } from '@/store/evals'
import { useTraceStore } from '@/store/trace'
import { showReadErrorToast } from '@/lib/data/toasts'
import FeedbackSubheader from '../evals/FeedbackSubheader.vue'
import FeedbackColumn from '../table/feedback-column/FeedbackColumn.vue'
import ExpectationColumn from '../table/ecpectation-column/ExpectationColumn.vue'
import { useAnnotationsStore } from '@/store/annotations'

const props = defineProps<TableProps>()
const emit = defineEmits<TableEmits>()

const evalsStore = useEvalsStore()
const traceStore = useTraceStore()
const toast = useToast()
const annotationsStore = useAnnotationsStore()
const showFeedback = ref(false)

function annotationColumns(kind: 'feedback' | 'expectation'): TableColumn[] {
  const summary = annotationsStore.tracesAnnotationsSummary
  const items = kind === 'feedback' ? summary?.feedback : summary?.expectations
  const names =
    items
      ?.map((item) => item.name)
      .filter((name) => props.selectedColumns.includes(`${name} (${kind})`)) ?? []
  return names.map((label) => ({
    key: `${label} (${kind})`,
    label,
    group: `${kind} (${names.length})`,
    format: (value) => tableCellToString(value) ?? '',
  }))
}

const feedback = computed(() => annotationColumns('feedback'))
const columns = computed(() => {
  const all: TableColumn[] = [
    { key: 'trace_id', label: 'ID' },
    {
      key: 'execution_time',
      label: 'execution time',
      sortable: true,
      format: (value) => getFormattedExecutionTime(Number(value)),
    },
    {
      key: 'state',
      label: 'state',
      format: (value) => TRACE_STATE_MAP[value as keyof typeof TRACE_STATE_MAP] ?? '',
    },
    { key: 'span_count', label: 'spans' },
    ...feedback.value,
    ...annotationColumns('expectation'),
    { key: 'evals', label: 'evals', format: (value) => tableCellToString(value) ?? '-' },
    { key: 'created_at', label: 'creation time', sortable: true },
  ]
  return all.filter((column) => props.selectedColumns.includes(column.key))
})

function onSort({ key, direction }: TableSort): void {
  const sortField = SORTED_FIELDS.find((field) => field === key)
  if (sortField) emit('sort', { sortField, sortOrder: direction })
}

// The evals store outlives this view: a dialog read that ends after it closed must not open
// the dialog over the next experiment.
let closed = false

// Trace and eval links open dialogs from the same table: the link clicked last wins over one
// whose read is still running, whichever kind it is.
let dialogRequest = 0

async function showEval(evalId: string, evalsIds: string[]): Promise<void> {
  const request = ++dialogRequest
  try {
    const evalData = await evalsStore.getProvider.getEvalById(props.artifactId, evalId)
    if (closed || request !== dialogRequest) return
    evalsStore.setEvalsIdsList(evalsIds)
    evalsStore.setCurrentEvalData([evalData])
  } catch (error) {
    showReadErrorToast(toast, error, getErrorMessage(error))
  }
}

async function showTrace(traceId: string): Promise<void> {
  const request = ++dialogRequest
  try {
    const snapsTree = await evalsStore.getTraceSpansTree(props.artifactId, traceId)
    if (closed || request !== dialogRequest) return
    evalsStore.setSelectedTrace(snapsTree, props.artifactId)
  } catch (error) {
    showReadErrorToast(toast, error, getErrorMessage(error))
  }
}

onBeforeUnmount(() => {
  closed = true
})
</script>

<style scoped>
.traces-table {
  max-height: 440px;
}

.cell {
  overflow: hidden;
  text-overflow: ellipsis;
  white-space: inherit;
  max-width: 100%;
  text-align: left;
}

.feedback-toggle,
.cell {
  cursor: pointer;
}

.evals-container,
.feedback-toggle {
  display: flex;
  gap: 7px;
  align-items: center;
}

.evals-count {
  flex: 0 0 auto;
  font-size: 14px;
  color: var(--p-text-link-color);
  font-weight: 500;
}
</style>
