<template>
  <LuiStepper v-model="currentStep" class="stepper" :items="stepItems">
    <template #title="{ item }">
      <span class="step-label">{{ item.label }}</span>
    </template>
    <template #default="{ activate }">
      <template v-if="currentStep === 1">
        <upload-data
          :errors="uploadDataErrors"
          :is-table-exist="isTableExist"
          :file="fileData"
          :min-columns-count="2"
          :min-rows-count="30"
          :resources="forecastingResources"
          sample-file-name="retail_sales.csv"
          @selectFile="onSelectFile"
          @removeFile="onRemoveFile"
        />
        <div class="navigation">
          <LuiButton
            label="Back"
            severity="secondary"
            @click="$router.push({ name: 'express-tasks' })"
          />
          <LuiButton
            data-testid="forecasting-continue"
            :disabled="!isStepAvailable(2)"
            @click="activate(2)"
          >
            <span style="font-weight: 500">Continue</span>
            <arrow-right width="14" height="14" />
          </LuiButton>
        </div>
      </template>
      <template v-else-if="currentStep === 2">
        <forecast-setup
          v-if="viewValues"
          v-model:frequency="frequency"
          v-model:aggregation="aggregation"
          v-model:preview-end-date="previewEndDate"
          :has-known-future="hasKnownFuture"
          :last-historical-date="lastHistoricalDate"
          :date-not-parseable="dateNotParseable"
          :target-not-numeric="targetNotNumeric"
          :preview-date-invalid="previewDateInvalid"
        />
        <table-view
          v-if="columnsCount && rowsCount && viewValues"
          :columns-count="columnsCount"
          :rows-count="rowsCount"
          :all-columns="getAllColumnNames"
          :value="viewValues"
          :target="targetCol"
          :selected-columns="selectedColumns"
          :export-callback="downloadCSV"
          :filters="getFilters"
          :columnTypes="columnTypes"
          :height-offset="150"
          @edit="setSelectedColumns"
          @change-filters="setFilters"
        >
          <template #column-header="{ column }">
            <forecast-column-header
              :column="column"
              :column-type="columnTypes[column]"
              :role="columnRole(column)"
              @set-date="setDateColumn"
              @set-target="setTargetColumn"
              @toggle-aux="toggleAux"
              @toggle-known-future="toggleKnownFuture"
            />
          </template>
        </table-view>
        <div class="navigation">
          <LuiButton label="Back" severity="secondary" @click="activate(1)" />
          <LuiButton data-testid="forecasting-train" :disabled="!isValid" @click="startTraining">
            <span style="font-weight: 500">Train</span>
            <arrow-right width="14" height="14" />
          </LuiButton>
        </div>
      </template>
      <template v-else>
        <forecasting-evaluate v-if="evaluateProps" v-bind="evaluateProps" />
      </template>
    </template>
  </LuiStepper>
  <ui-training v-model="isLoading" />
</template>

<script setup lang="ts">
import { LuiButton, LuiStepper } from '@luml/lui'
import { computed, ref, watch } from 'vue'
import type {
  Tasks,
  ForecastingRecord,
  ForecastingTrainPayload,
  ForecastingTrainingTable,
} from '@/lib/data-processing/interfaces'
import { useDataTable } from '@/hooks/useDataTable'
import { useForecastSetup } from '@/hooks/useForecastSetup'
import { useForecastingTraining } from '@/hooks/useForecastingTraining'
import { forecastingResources } from '@/constants/constants'
import { ArrowRight } from '@lucide/vue'
import UploadData from '@/components/ui/UploadData.vue'
import TableView from '@/components/table-view/index.vue'
import ForecastSetup from './ForecastSetup.vue'
import ForecastColumnHeader from './ForecastColumnHeader.vue'
import ForecastingEvaluate from './evaluate/index.vue'
import UiTraining from '@/components/ui/UiTraining.vue'
import { useRouteLeaveConfirm } from '@/hooks/useRouteLeaveConfirm'
import { dashboardFinishConfirmOptions } from '@/constants/confirm'

type Step = {
  id: number
  text: string
}

type TProps = {
  steps: Step[]
  task: Tasks.FORECASTING
}

const props = defineProps<TProps>()

const { setGuard } = useRouteLeaveConfirm(dashboardFinishConfirmOptions(() => {}))

const tableValidator = (size?: number, columns?: number, rows?: number) => {
  return {
    size: !!(size && size > 50 * 1024 * 1024),
    columns: !!(columns && columns < 2),
    rows: !!(rows && rows < 30),
  }
}

const {
  isTableExist,
  fileData,
  uploadDataErrors,
  isUploadWithErrors,
  columnsCount,
  rowsCount,
  getAllColumnNames,
  viewValues,
  selectedColumns,
  getFilters,
  columnTypes,
  onSelectFile,
  onRemoveFile,
  setSelectedColumns,
  downloadCSV,
  setFilters,
  getDataForTraining,
} = useDataTable(tableValidator)

const {
  isLoading,
  isTrainingSuccess,
  trainingData,
  trainingModelId,
  modelBlob,
  getTotalScore,
  getTestMetrics,
  getTrainingMetrics,
  startTraining: startForecastTraining,
  startPredict,
  downloadModel,
} = useForecastingTraining()

const currentStep = ref(1)
const historyRecords = ref<ForecastingRecord[]>([])

const visibleColumns = computed(() =>
  selectedColumns.value.length ? selectedColumns.value : getAllColumnNames.value,
)
const setupRows = computed(() => (viewValues.value ?? []) as Record<string, unknown>[])

const {
  targetCol,
  frequency,
  aggregation,
  previewEndDate,
  hasKnownFuture,
  lastHistoricalDate,
  dateNotParseable,
  targetNotNumeric,
  previewDateInvalid,
  isValid,
  config,
  columnRole,
  setDateColumn,
  setTargetColumn,
  toggleAux,
  toggleKnownFuture,
} = useForecastSetup(visibleColumns, setupRows)

const isStepAvailable = (id: number) => {
  if (currentStep.value === 3) return false

  if (id === 1) return true
  else if (id === 2) return isTableExist.value && !isUploadWithErrors.value
  else return false
}

const evaluateProps = computed(() => {
  const data = trainingData.value
  if (!data || !trainingModelId.value) return null
  return {
    totalScore: getTotalScore.value,
    testMetrics: getTestMetrics.value,
    trainingMetrics: getTrainingMetrics.value,
    modelConfig: data.model_config,
    chart: data.chart,
    history: historyRecords.value,
    modelId: trainingModelId.value,
    modelBlob: modelBlob.value,
    predict: startPredict,
    downloadModel,
  }
})

function tableToRecords(table: ForecastingTrainingTable): ForecastingRecord[] {
  const columns = Object.keys(table)
  const length = columns.length ? table[columns[0]].length : 0
  return Array.from({ length }, (_, i) =>
    Object.fromEntries(columns.map((col) => [col, table[col][i]])),
  )
}

const stepItems = computed(() =>
  props.steps.map(({ id, text }) => ({ label: text, disabled: !isStepAvailable(id) })),
)

async function startTraining() {
  if (!isValid.value) return

  const data = getDataForTraining()
  historyRecords.value = tableToRecords(data)
  const payload: ForecastingTrainPayload = {
    data,
    ...config.value,
  }
  await startForecastTraining(payload)

  if (isTrainingSuccess.value) {
    currentStep.value = 3
  }
}

watch(
  currentStep,
  (value) => {
    setGuard(value === 3)
  },
  { immediate: true },
)
</script>

<style scoped>
.stepper {
  padding-top: 32px;
}

.navigation {
  display: flex;
  gap: 24px;
  justify-content: flex-end;
}

@media (max-height: 1050px) {
  .navigation {
    position: fixed;
    bottom: 0;
    right: 0;
    background-color: var(--p-content-background);
    padding-top: 4px;
    padding-bottom: 44px;
    padding-right: 105px;
    width: 100%;
    z-index: 5;
  }
}

@media (max-width: 968px) {
  .navigation {
    position: fixed;
    bottom: 0;
    right: 0;
    background-color: var(--p-content-background);
    padding-top: 4px;
    padding-bottom: 44px;
    padding-right: 105px;
    width: 100%;
    z-index: 5;
  }
}

@media (max-width: 768px) {
  .stepper {
    padding-top: 16px;
  }
  .step-label {
    display: none;
  }
  .navigation {
    padding-right: 15px;
  }
}
</style>
