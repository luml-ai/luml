<template>
  <UiMultiTypeText v-if="!item.media" :title="item.title" :text="item.text"></UiMultiTypeText>
  <!-- New in product:PROP-005 B-33: a field that holds media shows it with the attachment
       preview and a download, in the same box as a text field. -->
  <div v-else class="item">
    <header class="header">
      <h4 class="title">{{ item.title }}</h4>
      <Button v-tooltip.left="'Download'" severity="secondary" variant="text">
        <template #icon>
          <Download :size="14" />
        </template>
      </Button>
    </header>
    <audio v-if="isAudioCell(item.media)" controls class="audio"></audio>
    <img v-else-if="isImageCell(item.media)" :src="item.media.image" :alt="item.title" class="image" />
    <video v-else controls class="video"></video>
  </div>
</template>

<script setup lang="ts">
import { Download } from 'lucide-vue-next'
import { Button } from '@/ui'
import UiMultiTypeText from '@/components/UiMultiTypeText/UiMultiTypeText.vue'
import { isAudioCell, isImageCell, type AudioCell, type ImageCell, type VideoCell } from '../EvalsDatasetsList/media'

export type SampleItem = { title: string; text?: string; media?: AudioCell | ImageCell | VideoCell }

defineProps<{ item: SampleItem }>()
</script>

<style scoped>
/* The box and header of UiMultiTypeText. */
.item {
  padding: 12px;
  border-radius: 8px;
  border: 1px solid var(--p-content-border-color);
  background-color: var(--p-content-background);
}
.header {
  margin-bottom: 18px;
  padding-bottom: 4px;
  display: flex;
  gap: 8px;
  align-items: center;
  justify-content: space-between;
  overflow: hidden;
  border-bottom: 1px solid var(--p-divider-border-color);
}
.title {
  font-size: 16px;
  font-weight: 500;
  overflow: hidden;
  text-overflow: ellipsis;
  white-space: nowrap;
}
.audio {
  display: block;
  width: 100%;
  height: 36px;
}
.image {
  display: block;
  width: 100%;
  border-radius: 4px;
}
.video {
  display: block;
  width: 100%;
  aspect-ratio: 16 / 9;
  border-radius: 4px;
  background-color: var(--p-surface-950);
}
</style>
