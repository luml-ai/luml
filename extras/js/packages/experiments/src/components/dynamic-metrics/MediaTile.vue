<template>
  <div
    ref="tile"
    class="media-tile"
    :class="{
      compact,
      cell: step === undefined,
      sound: kind === 'audio',
      clip: compact && kind === 'video',
    }"
  >
    <span v-if="failed" role="alert">Could not load media</span>
    <button
      v-else-if="compact && kind === 'video'"
      type="button"
      class="open thumbnail"
      :aria-label="`Play step ${step}`"
      :aria-busy="!frame && !frameFailed"
      @click="opened = true"
    >
      <img v-if="frame" :src="frame" alt="" />
      <span v-else-if="frameFailed">Could not load preview</span>
      <LuiSkeleton v-else width="100%" height="100%" />
      <span class="badge"><Play :size="12" /></span>
    </button>
    <LuiButton
      v-else-if="compact && kind === 'audio'"
      severity="secondary"
      variant="outlined"
      size="small"
      :aria-label="`Play step ${step}`"
      @click="opened = true"
    >
      <template #icon><Play :size="14" /></template>
    </LuiButton>
    <button
      v-else-if="kind === 'image' || (step === undefined && kind === 'video')"
      type="button"
      class="open"
      :class="{ video: kind === 'video' }"
      :aria-label="compact ? `Open step ${step}` : 'Open preview'"
      :aria-busy="stale || undefined"
      @click="opened = true"
    >
      <Play v-if="kind === 'video'" :size="14" />
      <ImagePreview
        v-else-if="url"
        :class="{ stale }"
        :content-url="url"
        :file-name="stale ? `${title} (loading)` : title"
      />
    </button>
    <MediaPreview v-else-if="url" :type="kind" :content-url="url" />
    <LuiDialog
      v-if="opened"
      v-model:visible="opened"
      :header="title"
      modal
      style="width: 100vw; max-width: 100vw; height: 100dvh; max-height: 100dvh"
    >
      <div class="preview">
        <header>
          <span>{{ fileName }}</span>
          <LuiButton
            label="Download"
            severity="secondary"
            variant="outlined"
            size="small"
            :disabled="!url || stale"
            @click="download"
          >
            <template #icon><Download :size="14" /></template>
          </LuiButton>
        </header>
        <div class="body">
          <span v-if="failed" role="alert">Could not load media</span>
          <LuiSkeleton v-else-if="stale" width="60%" height="60%" aria-label="Loading" />
          <template v-else-if="url">
            <ImagePreview v-if="kind === 'image'" :content-url="url" :file-name="title" />
            <MediaPreview v-else :type="kind" :content-url="url" />
          </template>
        </div>
      </div>
    </LuiDialog>
  </div>
</template>

<script setup lang="ts">
import { computed, ref } from 'vue'
import { useElementVisibility } from '@vueuse/core'
import { LuiButton, LuiDialog, LuiSkeleton } from '@luml/lui'
import { Download, Play } from '@lucide/vue'
import ImagePreview from '../../../../attachments/src/components/preview/ImagePreview.vue'
import MediaPreview from '../../../../attachments/src/components/preview/MediaPreview.vue'
import type { MediaKind } from '@/metric-buckets/types'
import { useMediaAttachment } from '@/hooks/useMediaAttachment'
import { useVideoThumbnail } from '@/hooks/useVideoThumbnail'

const props = defineProps<{
  modelId: string
  name: string
  label: string
  step?: number
  kind: MediaKind
  path?: string
  compact?: boolean
}>()
const tile = ref<HTMLElement>()
const visible = useElementVisibility(tile)
const opened = ref(false)
const title = computed(() =>
  props.step === undefined
    ? `${props.name} · ${props.label}`
    : `${props.name} · ${props.label} · step ${props.step}`,
)

// Grid recordings and eval videos load on demand. Grid images and video frames load as they scroll into view.
const needed = computed(() => {
  if (opened.value) return true
  if (props.compact) return props.kind === 'image' && visible.value
  return props.step !== undefined || props.kind !== 'video'
})
const { url, failed, stale, fileName, download } = useMediaAttachment(
  () => props.modelId,
  () => (needed.value ? props.path : undefined),
  () =>
    props.step === undefined
      ? `${props.name}_${props.label.slice(props.label.indexOf('.') + 1)}`
      : `${props.label}_step_${props.step}`,
  () => props.kind === 'image' && !props.compact,
)
const { frame, failed: frameFailed } = useVideoThumbnail(
  () => props.modelId,
  () => (props.compact && props.kind === 'video' ? props.path : undefined),
  () => visible.value,
)
</script>

<style scoped>
.media-tile,
.body {
  display: flex;
  align-items: center;
  justify-content: center;
  height: 110px;
  min-width: 0;
}
.sound {
  height: 36px;
}
.compact {
  height: 56px;
}
.clip {
  height: 96px;
}
.open {
  width: 100%;
  height: 100%;
  padding: 0;
  border: none;
  background: var(--p-content-background);
  border-radius: 4px;
  overflow: hidden;
  cursor: zoom-in;
}
.thumbnail {
  position: relative;
  display: flex;
  align-items: center;
  justify-content: center;
  background: var(--p-content-hover-background);
  color: var(--p-text-muted-color);
  font-size: 12px;
  cursor: pointer;
}
.thumbnail img {
  width: 100%;
  height: 100%;
  object-fit: contain;
}
.badge {
  position: absolute;
  left: 4px;
  bottom: 4px;
  display: flex;
  padding: 4px;
  border-radius: 50%;
  background: var(--p-surface-950);
  color: var(--p-surface-0);
  opacity: 0.8;
}
.media-tile :deep(.content-media) {
  width: 100%;
}
.media-tile :deep(video) {
  height: 100%;
  background: var(--p-surface-950);
  border-radius: 4px;
}
.media-tile :deep(audio) {
  height: 36px;
}
/*
 * The previous step's picture stays until the selected one is read. It dims only when the read
 * is slow: a quick one must not make the picture blink.
 */
.open :deep(.content-image.stale) {
  opacity: 0.4;
  transition: opacity 0.15s linear 0.25s;
}
.open :deep(.content-image),
.body :deep(.content-image) {
  align-items: center;
}
.cell,
.cell :deep(audio) {
  height: 32px;
}
.cell:not(.sound) {
  width: 96px;
}
.cell .open {
  cursor: pointer;
}
.cell .open :deep(img) {
  width: 100%;
  height: 100%;
  object-fit: cover;
}
.cell .video {
  display: flex;
  justify-content: center;
  align-items: center;
  background: var(--p-surface-950);
  color: var(--p-surface-0);
}
.preview {
  display: flex;
  flex-direction: column;
  gap: 12px;
  height: calc(100vh - 100px);
}
.preview header {
  display: flex;
  align-items: center;
  justify-content: space-between;
  gap: 12px;
  font-size: 14px;
}
.preview header span {
  overflow: hidden;
  white-space: nowrap;
  text-overflow: ellipsis;
}
.body {
  flex: 1 1 0;
  min-height: 0;
  border: 1px solid var(--p-content-border-color);
  background: var(--p-content-background);
  border-radius: 8px;
  padding: 12px;
}
.body :deep(.content-media) {
  width: 100%;
}
.body :deep(video) {
  max-height: 100%;
  max-width: 100%;
}
</style>
