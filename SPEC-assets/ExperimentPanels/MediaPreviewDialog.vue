<template>
  <ExperimentsScalableDialog :visible="true" :title="title">
    <div class="preview">
      <!-- As FilePreviewHeader.vue of @luml/attachments: the name and a download. -->
      <header class="preview-header">
        <span class="preview-name">{{ fileName }}</span>
        <Button label="Download" severity="secondary" variant="outlined" size="small">
          <template #icon>
            <Download :size="14" />
          </template>
        </Button>
      </header>
      <div class="preview-body">
        <img v-if="image" :src="image" :alt="title" />
        <video v-else controls></video>
      </div>
    </div>
  </ExperimentsScalableDialog>
</template>

<script setup lang="ts">
// The preview a click on an image or video opens, in a media panel and in an evals cell:
// the maximized dialog of a chart with the attachment preview inside (product:PROP-005 B-21).
import { Download } from 'lucide-vue-next'
import { Button } from '@/ui'
import ExperimentsScalableDialog from '@/ui/ExperimentsScalableDialog.vue'

defineProps<{ title: string; fileName: string; image?: string }>()
</script>

<style scoped>
.preview {
  height: calc(100vh - 100px);
  display: flex;
  flex-direction: column;
  gap: 12px;
}
.preview-header {
  display: flex;
  align-items: center;
  justify-content: space-between;
  gap: 12px;
  font-size: 14px;
}
.preview-name {
  overflow: hidden;
  text-overflow: ellipsis;
  white-space: nowrap;
}
/* As the image and media previews of @luml/attachments (ImagePreview.vue, MediaPreview.vue). */
.preview-body {
  flex: 1 1 0;
  min-height: 0;
  display: flex;
  align-items: center;
  justify-content: center;
  padding: 12px;
  border-radius: 8px;
  border: 1px solid var(--p-content-border-color);
  background-color: var(--p-content-background);
}
.preview-body img {
  width: 100%;
  max-height: 100%;
  object-fit: contain;
}
.preview-body video {
  height: 100%;
  max-width: 100%;
  aspect-ratio: 16 / 9;
  background-color: var(--p-surface-950);
  border-radius: 4px;
}
</style>
