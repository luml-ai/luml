<template>
  <div class="iframe-wrapper">
    <iframe
      ref="frame"
      :src="url"
      :style="{ zoom: zoom / 100 }"
      sandbox="allow-scripts"
      class="iframe"
      @load="pushTheme"
    ></iframe>
    <UiZoom
      :model-value="zoom.toString()"
      @zoom-out="zoomOut"
      @zoom-in="zoomIn"
      @update:model-value="(value) => zoomChange(Number(value))"
      class="zoom-button"
    />
  </div>
</template>

<script setup lang="ts">
import { ref, watch } from 'vue'
import UiZoom from '@/components/ui/UiZoom.vue'
import { useThemeStore } from '@/stores/theme'

type Props = {
  url: string
}

defineProps<Props>()

const zoom = ref(100)
const frame = ref<HTMLIFrameElement | null>(null)
const themeStore = useThemeStore()

function pushTheme(): void {
  // The sandbox gives the frame an opaque origin.
  frame.value?.contentWindow?.postMessage(
    { type: 'luml:theme', theme: themeStore.getCurrentTheme },
    '*',
  )
}

watch(() => themeStore.getCurrentTheme, pushTheme)

function zoomOut() {
  const newZoom = zoom.value - 25
  zoom.value = Math.max(newZoom, 20)
}

function zoomIn() {
  const newZoom = zoom.value + 25
  zoom.value = Math.min(newZoom, 400)
}

function zoomChange(value: number) {
  if (!Number.isFinite(value)) {
    return
  }
  zoom.value = Math.min(Math.max(value, 20), 400)
}
</script>

<style scoped>
.iframe-wrapper {
  width: 100%;
  height: calc(100vh - 310px);
  border: 1px solid var(--p-content-border-color);
  background-color: var(--p-card-background);
  border-radius: 8px;
  box-shadow: var(--card-shadow);
  overflow: auto;
  position: relative;
}
.iframe {
  background-color: #fff;
  width: 100%;
  min-height: 100%;
  border: none;
  outline: none;
  display: block;
}
.zoom-button {
  position: absolute;
  top: 10px;
  right: 10px;
}
</style>
