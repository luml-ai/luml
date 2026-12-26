<template>
  <UiMultiTypeText v-if="!media" :title="title" :text="value" />
  <div v-else class="item">
    <header>
      <h4>{{ title }}</h4>
      <Button
        v-tooltip.left="'Download'"
        aria-label="Download"
        severity="secondary"
        variant="text"
        :disabled="!url"
        @click="download"
      >
        <template #icon><Download :size="14" /></template>
      </Button>
    </header>
    <span v-if="failed" role="alert">Could not load media</span>
    <template v-else-if="url">
      <ImagePreview v-if="media.kind === 'image'" :content-url="url" :file-name="title" />
      <MediaPreview v-else :type="media.kind" :content-url="url" />
    </template>
  </div>
</template>

<script setup lang="ts">
import { computed } from 'vue'
import { Button } from 'primevue'
import { Download } from '@lucide/vue'
import ImagePreview from '../../../../../attachments/src/components/preview/ImagePreview.vue'
import MediaPreview from '../../../../../attachments/src/components/preview/MediaPreview.vue'
import UiMultiTypeText from '../../ui/UiMultiTypeText.vue'
import { useEvalsStore } from '@/store/evals'
import { useMediaAttachment } from '@/hooks/useMediaAttachment'
import { isEvalMedia } from '../evalMedia'

const props = defineProps<{ modelId: string; title: string; value: unknown }>()
const store = useEvalsStore()
const media = computed(() => (isEvalMedia(props.value) ? props.value._media : null))
const { url, failed, download } = useMediaAttachment(
  () => props.modelId,
  () => media.value?.file_path,
  () => `${store.currentEvalId}_${props.title}`,
)
</script>

<style scoped>
.item {
  padding: 12px;
  border-radius: 8px;
  border: 1px solid var(--p-content-border-color);
  background: var(--p-content-background);
}
header {
  margin-bottom: 18px;
  padding-bottom: 4px;
  display: flex;
  gap: 8px;
  align-items: center;
  justify-content: space-between;
  overflow: hidden;
  border-bottom: 1px solid var(--p-divider-border-color);
}
h4 {
  font-size: 16px;
  font-weight: 500;
  overflow: hidden;
  text-overflow: ellipsis;
  white-space: nowrap;
}
.item :deep(.content-image),
.item :deep(.content-media) {
  height: auto;
}
.item :deep(audio) {
  height: 36px;
  max-width: none;
}
.item :deep(img),
.item :deep(video) {
  width: 100%;
  border-radius: 4px;
}
.item :deep(video) {
  max-width: none;
  aspect-ratio: 16 / 9;
  background: var(--p-surface-950);
}
</style>
