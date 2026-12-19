<template>
  <ExperimentList
    class="h-[calc(100vh-320px)]"
    :rows="experimentsStore.experiments"
    :selected="experimentsStore.selectedExperiments"
    :columns="columnWidths"
    :min-width="minimumWidth"
    :loading="experimentsStore.isLoading"
    empty="No experiments found."
    @open="onRowClick"
    @select="experimentsStore.setSelectedExperiments"
    @lazy-load="experimentsStore.onLazyLoad"
  >
    <template #header>
      <div
        v-for="column in columns"
        :key="column.key"
        role="columnheader"
        v-tooltip.top="column.metric ? column.label : null"
        class="truncate"
      >
        {{ column.label }}
      </div>
    </template>
    <template #row="{ row }">
      <div v-for="column in columns" :key="column.key" role="cell">
        <span
          v-if="column.metric"
          v-tooltip.top="String(row.dynamic_params?.[column.label] ?? '')"
          class="line-clamp-1"
        >
          {{ row.dynamic_params?.[column.label] ?? '-' }}
        </span>
        <div
          v-else-if="column.label === 'Experiment name'"
          v-tooltip.top="row.name.length > 14 ? row.name : null"
        >
          {{ cutStringOnMiddle(row.name, 14) }}
        </div>
        <div v-else-if="column.label === 'Creation time'" class="flex items-center gap-2">
          <component
            :is="getStatusIconInfo(row.status).icon"
            :size="14"
            :color="getStatusIconInfo(row.status).color"
          />
          <span>{{ dateToText(row.created_at) }}</span>
        </div>
        <ColumnDescription
          v-else-if="column.label === 'Description'"
          :description="row.description"
        />
        <ColumnTags v-else-if="column.label === 'Tags'" :tags="row.tags || []" :width="180" />
        <template v-else-if="column.label === 'Duration'">
          <span
            v-if="typeof row.duration === 'number'"
            v-tooltip.top="durationToText(row.duration)"
            class="line-clamp-1"
          >
            {{ durationToText(row.duration) }}
          </span>
          <span v-else>-</span>
        </template>
        <template v-else-if="column.label === 'Source'">
          <div v-if="row.source" class="flex items-center gap-2">
            <FileChartLine :size="14" color="var(--p-primary-color)" class="shrink-0" />
            <span class="truncate">{{ row.source }}</span>
          </div>
          <span v-else>-</span>
        </template>
        <div v-else-if="column.label === 'Models'" class="flex items-center h-16" @click.stop>
          <ExperimentModelsListColumn :models="row.models || []" />
        </div>
      </div>
    </template>
  </ExperimentList>
</template>

<script setup lang="ts">
import ExperimentList from '@/components/table/ExperimentList.vue'
import { useExperimentsStore } from '@/store/experiments'
import { computed, onBeforeUnmount, watch } from 'vue'
import { FileChartLine } from '@lucide/vue'
import { dateToText, durationToText } from '@/helpers/date'
import { CONSTANTS_COLUMNS, getStatusIconInfo } from './experiment.const'
import ColumnTags from '@/components/table/ColumnTags.vue'
import ColumnDescription from '@/components/table/ColumnDescription.vue'
import ExperimentModelsListColumn from './ExperimentModelsListColumn.vue'
import { cutStringOnMiddle } from '@/helpers/string'
import { ROUTE_NAMES } from '@/router/router.const'
import { useRouter } from 'vue-router'
import type { Experiment } from '@/store/experiments/experiments.interface'

interface Props {
  groupsIds: string[]
  dynamicMetrics: string[]
}

const props = defineProps<Props>()

const experimentsStore = useExperimentsStore()
const router = useRouter()

const widths: Record<string, number> = {
  'Creation time': 215,
  Description: 302,
  Tags: 215,
  Duration: 126,
}
const columns = computed(() =>
  [
    ...CONSTANTS_COLUMNS.map((label) => ({
      key: label,
      label,
      width: widths[label] ?? 180,
      metric: false,
    })),
    ...props.dynamicMetrics.map((label) => ({
      key: 'metric:' + label,
      label,
      width: 180,
      metric: true,
    })),
  ].filter((column) => experimentsStore.visibleColumns.includes(column.label)),
)
const columnWidths = computed(() =>
  columns.value.map(({ width }) => `minmax(${width}px, 1fr)`).join(' '),
)
const minimumWidth = computed(
  () => columns.value.reduce((sum, column) => sum + column.width, 40) + 'px',
)

function onRowClick({ id, group_id: groupId }: Experiment): void {
  if (!id || !groupId) return
  router.push({
    name: ROUTE_NAMES.EXPERIMENT_OVERVIEW,
    params: { groupId: groupId, experimentId: String(id) },
  })
}

watch(
  () => props.dynamicMetrics,
  (metricsColumns) => {
    experimentsStore.setTableColumns([...CONSTANTS_COLUMNS, ...metricsColumns])
    experimentsStore.setVisibleColumns([...CONSTANTS_COLUMNS, ...metricsColumns.slice(0, 20)])
  },
  { immediate: true },
)

watch(
  () => props.groupsIds,
  (val) => {
    experimentsStore.setQueryParams({
      ...experimentsStore.queryParams,
      group_ids: val,
    })
  },
  { immediate: true },
)

onBeforeUnmount(() => {
  experimentsStore.reset()
})
</script>

<style scoped></style>
