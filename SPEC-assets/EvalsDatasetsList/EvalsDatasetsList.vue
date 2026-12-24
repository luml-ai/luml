<template>
  <Skeleton v-if="loading" style="height: 210px; margin-bottom: 20px"></Skeleton>
  <div v-else-if="datasets.length" class="evals-list">
    <EvalsDataset v-for="item of datasets" :key="item.datasetId" :data="item" :models-info="modelsInfo"></EvalsDataset>
  </div>
  <div v-else-if="emptyMessage" class="empty-message">{{ emptyMessage }}</div>
  <MediaPreviewDialog v-if="preview" :title="preview.title" :file-name="preview.fileName" :image="preview.image" />
</template>

<script setup lang="ts">
// Fork of blocks/EvalsDatasetsList: only the table cells change (see EvalsTable.vue).
import type { EvalsDatasetData, ModelInfo } from '@/blocks/EvalsDatasetsList/evals'
import { Skeleton } from '@/ui'
import MediaPreviewDialog from '../ExperimentPanels/MediaPreviewDialog.vue'
import EvalsDataset from './EvalsDataset.vue'
import type { MediaPreview } from './media'

type Props = {
  datasets: EvalsDatasetData[]
  modelsInfo: Record<string, ModelInfo>
  loading?: boolean
  emptyMessage?: string
  /** The preview a click on an image or video cell opens (the same maximized dialog as a chart). */
  preview?: MediaPreview
}

defineProps<Props>()
</script>

<style scoped>
.evals-list {
  display: flex;
  flex-direction: column;
  gap: 20px;
}

.empty-message {
  font-size: 16px;
  color: var(--p-form-field-float-label-color);
  text-align: center;
  padding: 20px;
  flex: 1 1 auto;
  display: flex;
  align-items: center;
  justify-content: center;
}
</style>
