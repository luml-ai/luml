<template>
  <LumlflowDataTable
    :value="experiments"
    table-style="table-layout: fixed"
    :selection="selectedExperiments"
    data-key="id"
  >
    <template #empty>
      <div class="empty">No experiments found.</div>
    </template>
    <Column selection-mode="multiple" style="width: 40px"></Column>
    <Column
      v-if="showColumn('Experiment name')"
      field="name"
      header="Experiment name"
      style="width: 180px"
    >
      <template #body="slotProps">
        <!-- UIP-007: underlined, as names are in LUML, to show the row opens the experiment. -->
        <div v-tooltip.top="slotProps.data.name.length > 14 ? slotProps.data.name : null" class="experiment-name">
          {{ cutStringOnMiddle(slotProps.data.name, 14) }}
        </div>
      </template>
    </Column>
    <Column
      v-if="showColumn('Creation time')"
      field="created_at"
      header="Creation time"
      style="width: 215px"
    >
      <template #body="slotProps">
        <div class="cell-row">
          <component
            :is="getStatusIconInfo(slotProps.data.status).icon"
            :size="14"
            :color="getStatusIconInfo(slotProps.data.status).color"
          />
          <span>{{ slotProps.data.created_at }}</span>
        </div>
      </template>
    </Column>
    <Column
      v-if="showColumn('Description')"
      field="description"
      header="Description"
      style="width: 302px"
    >
      <template #body="slotProps">
        <ColumnDescription :description="slotProps.data.description" />
      </template>
    </Column>
    <Column v-if="showColumn('Tags')" field="tags" header="Tags" style="width: 215px">
      <template #body="slotProps">
        <ColumnTags :tags="slotProps.data.tags || []" :width="180" />
      </template>
    </Column>
    <Column v-if="showColumn('Duration')" field="duration" header="Duration" style="width: 126px">
      <template #body="slotProps">
        <span v-if="slotProps.data.duration" v-tooltip.top="slotProps.data.duration" class="clamp">
          {{ slotProps.data.duration }}
        </span>
        <span v-else>-</span>
      </template>
    </Column>
    <Column v-if="showColumn('Source')" field="source" header="Source" style="width: 180px">
      <template #body="slotProps">
        <div v-if="slotProps.data.source" class="cell-row">
          <FileChartLine :size="14" color="var(--p-primary-color)" class="no-shrink" />
          <span class="clamp">{{ slotProps.data.source }}</span>
        </div>
        <span v-else>-</span>
      </template>
    </Column>
    <Column
      v-if="showColumn('Models')"
      field="models"
      header="Models"
      style="width: 180px"
      body-class="lumlflow-cell-flush"
    >
      <template #body="slotProps">
        <div class="models-cell">
          <ExperimentModelsListColumn :models="slotProps.data.models" />
        </div>
      </template>
    </Column>
    <template v-for="metric in dynamicMetrics" :key="metric">
      <Column v-if="showColumn(metric)" :field="metric" style="width: 180px">
        <template #header>
          <div v-tooltip.top="metric" class="clamp">{{ metric }}</div>
        </template>
        <template #body="slotProps">
          <span
            v-tooltip.top="
              slotProps.data.dynamic_params?.[metric]
                ? String(slotProps.data.dynamic_params?.[metric])
                : null
            "
            class="clamp"
          >
            {{ slotProps.data.dynamic_params?.[metric] || '-' }}
          </span>
        </template>
      </Column>
    </template>
  </LumlflowDataTable>
</template>

<script setup lang="ts">
import { computed } from 'vue'
import { FileChartLine } from 'lucide-vue-next'
import { Column } from '@/ui'
import LumlflowDataTable from '@/ui/LumlflowDataTable.vue'
import ColumnTags from '@/blocks/ExperimentsGroupsTable/ColumnTags.vue'
import ColumnDescription from '@/blocks/ExperimentsGroupsTable/ColumnDescription.vue'
import { cutStringOnMiddle } from '@/blocks/ExperimentsGroupsTable/groups'
import ExperimentModelsListColumn from '@/blocks/ExperimentTable/ExperimentModelsListColumn.vue'
import { getStatusIconInfo, type Experiment } from '@/blocks/ExperimentTable/experiments'

type Props = {
  experiments: Experiment[]
  dynamicMetrics: string[]
  visibleColumns: string[]
  selectedIds?: string[]
}

const props = defineProps<Props>()

const selectedExperiments = computed(() =>
  props.experiments.filter((experiment) => props.selectedIds?.includes(experiment.id)),
)

function showColumn(columnTitle: string): boolean {
  return props.visibleColumns.includes(columnTitle)
}
</script>

<style scoped>
.experiment-name {
  text-decoration: underline;
}
.empty {
  text-align: center;
  height: 100%;
  display: flex;
  align-items: center;
  justify-content: center;
}

.cell-row {
  display: flex;
  align-items: center;
  gap: 0.5rem;
}

.no-shrink {
  flex-shrink: 0;
}

.clamp {
  display: -webkit-box;
  -webkit-box-orient: vertical;
  -webkit-line-clamp: 1;
  line-clamp: 1;
  overflow: hidden;
  text-overflow: ellipsis;
}

.models-cell {
  padding: 0.5rem 1rem;
  width: 100%;
  height: 100%;
  display: flex;
  align-items: center;
}
</style>
