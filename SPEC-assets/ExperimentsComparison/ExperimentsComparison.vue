<template>
  <MainTemplate>
    <div>
      <header class="header">
        <h2 class="title">Experiments comparison</h2>
      </header>
      <div class="models">
        <div v-for="(model, index) in Object.values(modelsInfo)" :key="index" class="model">
          <div class="model-circle" :style="{ backgroundColor: model.color }"></div>
          <div>{{ model.name }}</div>
        </div>
      </div>
      <div class="content">
        <StaticParametersMultiple :parameters-list="staticParams" :models-info="modelsInfo" />
        <!-- product:PROP-005 B-41: experiments of one group use its layout (`groupName`); of
             different groups, the automatic order. -->
        <h2 class="title">Dynamic Metrics</h2>
        <ExperimentPanels :panels="panels" :models-info="modelsInfo" :folded="folded" :group-name="groupName" />
        <EvalsDatasetsList v-if="evalsDatasets" :datasets="evalsDatasets" :models-info="modelsInfo" />
      </div>
    </div>
  </MainTemplate>
</template>

<script setup lang="ts">
// Fork of pages/lumlflow/ExperimentsComparison with blocks/CompareView and
// blocks/ExperimentSnapshot inlined: the chart grid becomes ExperimentPanels, and the evals
// table is the fork with media cells.
import type { ModelsInfo } from '@/blocks/DynamicMetrics/DynamicMetrics.vue'
import StaticParametersMultiple, { type ModelStaticParams } from '@/blocks/ExperimentSnapshot/StaticParametersMultiple.vue'
import MainTemplate from '@/pages/lumlflow/HomePage/MainTemplate.vue'
import type { EvalsDatasetData } from '@/blocks/EvalsDatasetsList/evals'
import EvalsDatasetsList from '../EvalsDatasetsList/EvalsDatasetsList.vue'
import ExperimentPanels from '../ExperimentPanels/ExperimentPanels.vue'
import type { Panel } from '../ExperimentPanels/panels'

type Props = {
  modelsInfo: ModelsInfo
  staticParams: ModelStaticParams[]
  panels: Panel[]
  folded?: string[]
  evalsDatasets?: EvalsDatasetData[]
  /** Set when every compared experiment is in this group. */
  groupName?: string
}

withDefaults(defineProps<Props>(), { folded: undefined, evalsDatasets: undefined, groupName: undefined })
</script>

<style scoped>
/* ComparisonHeader.vue */
.header {
  display: flex;
  justify-content: space-between;
  align-items: center;
  padding-bottom: 20px;
  min-height: 60px;
}

/* ComparisonModelsList.vue */
.models {
  display: flex;
  flex-wrap: wrap;
  gap: 8px;
  padding-bottom: 20px;
}
.model {
  padding: 4px 8px;
  display: flex;
  align-items: center;
  gap: 8px;
  font-size: 14px;
  border: 1px solid var(--p-content-border-color);
  background: var(--p-card-background);
  border-radius: 8px;
}
.model-circle {
  width: 12px;
  height: 12px;
  flex: 0 0 auto;
  border-radius: 50%;
}

/* ExperimentSnapshot.vue */
.content {
  display: flex;
  flex-direction: column;
  gap: 20px;
}
</style>
