<template>
  <div class="toolbar">
    <div class="zoom">
      <Button variant="text" severity="secondary" size="small" class="zoom-button" aria-label="Zoom out">
        <template #icon>
          <ZoomOut :size="14" />
        </template>
      </Button>
      <div class="zoom-value">
        <input :value="zoom" type="number" class="zoom-input" aria-label="Zoom" />
        <span>%</span>
      </div>
      <Button variant="text" severity="secondary" size="small" class="zoom-button" aria-label="Zoom in">
        <template #icon>
          <ZoomIn :size="14" />
        </template>
      </Button>
    </div>
    <span v-tooltip.left="connectionsLabel" class="tip">
      <Button
        class="pointer-button"
        :class="{ 'pointer-button--on': showAllConnections }"
        variant="text"
        severity="secondary"
        size="small"
        :aria-label="connectionsLabel"
        :aria-pressed="showAllConnections"
      >
        <template #icon>
          <Waypoints :size="14" />
        </template>
      </Button>
    </span>
    <span v-tooltip.left="'Reset layout'" class="tip">
      <Button class="pointer-button" variant="text" severity="secondary" size="small" aria-label="Reset layout" :disabled="!canResetLayout">
        <template #icon>
          <LayoutGrid :size="14" />
        </template>
      </Button>
    </span>
    <span v-tooltip.left="'Full screen'" class="tip">
      <Button class="pointer-button" variant="text" severity="secondary" size="small" aria-label="Full screen">
        <template #icon>
          <Maximize2 :size="14" />
        </template>
      </Button>
    </span>
  </div>
</template>

<script setup lang="ts">
import { computed } from 'vue'
import { LayoutGrid, Maximize2, Waypoints, ZoomIn, ZoomOut } from 'lucide-vue-next'
import { Button } from '@/ui'

// Fork of blocks/NotebookCanvasView/NotebooksCanvasToolbar.vue: the hand / pointer switch goes,
// "Show all connections", Reset layout and Full screen come in.
const props = defineProps<{ zoom: string; showAllConnections?: boolean; canResetLayout?: boolean }>()

const connectionsLabel = computed(() => (props.showAllConnections ? 'Hide all connections' : 'Show all connections'))
</script>

<style scoped>
.toolbar {
  position: absolute;
  bottom: 1rem;
  right: 1rem;
  background-color: var(--p-card-background);
  box-shadow: var(--p-card-shadow);
  padding: 0.5rem;
  border-radius: 0.5rem;
  display: flex;
  flex-direction: column;
  align-items: center;
  gap: 0.5rem;
  z-index: 5;
}
.zoom {
  border-radius: 8px;
  border: 0.5px solid var(--p-content-border-color);
  background-color: var(--p-card-background);
  box-shadow: var(--p-card-shadow);
  display: flex;
  flex-direction: column;
  align-items: center;
  gap: 8px;
  padding: 6px 8px;
}
.zoom-button {
  padding: 0 !important;
}
.zoom-value {
  font-size: 10px;
}
.zoom-input {
  min-width: 0;
  border: none;
  outline: none;
  font-family: 'Inter', sans-serif;
  color: var(--p-text-color);
  background: transparent;
  display: inline-block;
  width: 23px;
  font-size: inherit;
  text-align: right;
  -moz-appearance: textfield;
}
.zoom-input::-webkit-inner-spin-button,
.zoom-input::-webkit-outer-spin-button {
  -webkit-appearance: none;
  margin: 0;
}
.tip {
  display: flex;
}
.pointer-button {
  padding: 0.25rem !important;
  width: auto !important;
  height: auto !important;
}
.pointer-button--on {
  color: var(--p-primary-color) !important;
  background-color: var(--p-highlight-background) !important;
}
</style>
