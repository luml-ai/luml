<template>
  <div ref="tile" class="media-tile" :class="{ compact, sound: kind === 'audio' }">
    <span v-if="failed" role="alert">Could not load media</span>
    <Button
      v-else-if="compact && kind !== 'image'"
      severity="secondary"
      variant="outlined"
      size="small"
      :aria-label="`Play step ${step}`"
      @click="opened = true"
    >
      <template #icon><Play :size="14" /></template>
    </Button>
    <button
      v-else-if="kind === 'image'"
      type="button"
      class="open"
      :aria-label="compact ? `Open step ${step}` : 'Open preview'"
      @click="opened = true"
    >
      <ImagePreview v-if="url" :content-url="url" :file-name="title" />
    </button>
    <MediaPreview v-else-if="url" :type="kind" :content-url="url" />
    <Dialog
      v-if="opened"
      v-model:visible="opened"
      :header="title"
      modal
      block-scroll
      class="p-dialog-maximized"
    >
      <div class="preview">
        <header>
          <span>{{ fileName }}</span>
          <Button
            label="Download"
            severity="secondary"
            variant="outlined"
            size="small"
            :disabled="!blob"
            @click="blob && downloadFileFromBlob(blob, fileName)"
          >
            <template #icon><Download :size="14" /></template>
          </Button>
        </header>
        <div class="body">
          <span v-if="failed" role="alert">Could not load media</span>
          <template v-else-if="url">
            <ImagePreview v-if="kind === 'image'" :content-url="url" :file-name="title" />
            <MediaPreview v-else :type="kind" :content-url="url" />
          </template>
        </div>
      </div>
    </Dialog>
  </div>
</template>

<script setup lang="ts">
import { computed, ref, shallowRef, watch } from 'vue'
import { useElementVisibility, useObjectUrl } from '@vueuse/core'
import { Button, Dialog } from 'primevue'
import { Download, Play } from '@lucide/vue'
import ImagePreview from '../../../../attachments/src/components/preview/ImagePreview.vue'
import MediaPreview from '../../../../attachments/src/components/preview/MediaPreview.vue'
import type { MediaKind } from '@/metric-buckets/types'
import { useEvalsStore } from '@/store/evals'
import { downloadFileFromBlob } from '@/helpers/files'

const props = defineProps<{
  modelId: string
  name: string
  label: string
  step: number
  kind: MediaKind
  path?: string
  compact?: boolean
}>()
const store = useEvalsStore()
const tile = ref<HTMLElement>()
const visible = useElementVisibility(tile)
const opened = ref(false)
const failed = ref(false)
const blob = shallowRef<Blob>()
const url = useObjectUrl(blob)
const title = computed(() => `${props.name} · ${props.label} · step ${props.step}`)
const fileName = computed(() => {
  const extension =
    props.path?.match(/\.(png|jpe?g|gif|webp|wav|mp3|ogg|mp4|webm|ogv)$/i)?.[0] ?? ''
  return `${props.label.replace(/[/\\]/g, '_')}_step_${props.step}${extension}`
})

// A grid can span a long run. Fetch visible images only, and recordings on demand.
const needed = computed(
  () => opened.value || !props.compact || (props.kind === 'image' && visible.value),
)
watch(
  [() => props.modelId, () => props.path, needed],
  async ([id, path, load], _, onCleanup) => {
    blob.value = undefined
    failed.value = false
    if (!load || !path) return
    let active = true
    onCleanup(() => {
      active = false
    })
    try {
      const data = await store.getProvider.readAttachment?.(id, path)
      if (!data?.size) throw new Error('Empty attachment')
      if (active) blob.value = data
    } catch {
      if (active) failed.value = true
    }
  },
  { immediate: true },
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
.open :deep(.content-image),
.body :deep(.content-image) {
  align-items: center;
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
