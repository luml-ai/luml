<template>
  <UiCard>
    <template #header-left>
      <h3 class="card__title">
        <Braces :size="20" color="var(--p-primary-color)" />
        {{ data.datasetId }}
      </h3>
    </template>
    <EvalsScoresMultiple v-if="data.charts" :charts="data.charts"></EvalsScoresMultiple>
    <EvalsScoresSingle v-else :scores="data.scores"></EvalsScoresSingle>
    <EvalsTable
      :groups="data.groups"
      :rows="data.rows"
      :models-info="modelsInfo"
      :feedback-summary="data.feedbackSummary"
    ></EvalsTable>
  </UiCard>
</template>

<script setup lang="ts">
import type { EvalsDatasetData, ModelInfo } from '@/blocks/EvalsDatasetsList/evals'
import { Braces } from 'lucide-vue-next'
import UiCard from '@/components/UiCard/UiCard.vue'
import EvalsScoresSingle from '@/components/EvalsScoresMultiple/EvalsScoresSingle.vue'
import EvalsScoresMultiple from '@/components/EvalsScoresMultiple/EvalsScoresMultiple.vue'
import EvalsTable from './EvalsTable.vue'

type Props = {
  data: EvalsDatasetData
  modelsInfo: Record<string, ModelInfo>
}

defineProps<Props>()
</script>

<style scoped>
.card__title {
  font-size: 20px;
  display: flex;
  align-items: center;
  gap: 4px;
}
</style>
