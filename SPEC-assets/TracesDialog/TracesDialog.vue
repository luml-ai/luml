<template>
  <EvalTracesDialog :visible="visible">
    <TracesInputs :inputs="inputs" :model-names="models.map((model) => model.name)"></TracesInputs>
    <div class="main-content">
      <EvalsIdTabs v-if="evalIds && evalIds.length > 1" :ids="evalIds" :value="currentEvalId ?? evalIds[0]!">
        <template #default="{ id }">
          <div class="tab-content">{{ id }}</div>
        </template>
      </EvalsIdTabs>
      <div class="models">
        <TracesModel
          v-for="model in models"
          :key="model.id"
          :model="model"
          :annotations-editable="annotationsEditable"
          :scores-initially-expanded="scoresExpanded"
        ></TracesModel>
      </div>
    </div>
  </EvalTracesDialog>
</template>

<script setup lang="ts">
// Fork of blocks/TracesDialog: the eval sample view an ID in the evals table opens, with
// media in its fields (product:PROP-005 B-33).
import EvalTracesDialog from '@/ui/EvalTracesDialog.vue'
import EvalsIdTabs from '@/ui/EvalsIdTabs.vue'
import TracesInputs from './TracesInputs.vue'
import type { SampleItem } from './TracesItem.vue'
import TracesModel, { type MediaEvalModel } from './TracesModel.vue'

type Props = {
  visible?: boolean
  inputs: SampleItem[]
  models: MediaEvalModel[]
  annotationsEditable: boolean
  scoresExpanded?: boolean
  evalIds?: string[]
  currentEvalId?: string
}

withDefaults(defineProps<Props>(), { visible: true, scoresExpanded: false, evalIds: undefined, currentEvalId: undefined })
</script>

<style scoped>
.main-content {
  flex: 1 1 auto;
  display: flex;
  flex-direction: column;
  gap: 16px;
  overflow: hidden;
}

.models {
  display: flex;
  overflow-x: auto;
  flex: 1 1 auto;
}

.tab-content {
  max-width: 70px;
  overflow: hidden;
  white-space: nowrap;
  text-overflow: ellipsis;
}
</style>
