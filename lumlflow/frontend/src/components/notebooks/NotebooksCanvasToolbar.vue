<template>
  <div class="toolbar">
    <UiZoom
      v-model="zoom"
      :align="'vertical'"
      @zoom-in="emit('zoomIn')"
      @zoom-out="emit('zoomOut')"
      @zoom-change="(value) => emit('zoomChange', value)"
    />
    <span v-tooltip.left="connectionsLabel" class="flex">
      <Button
        class="pointer-button"
        :class="{ 'pointer-button--on': showAllConnections }"
        variant="text"
        severity="secondary"
        size="small"
        :aria-label="connectionsLabel"
        :aria-pressed="showAllConnections"
        @click="showAllConnections = !showAllConnections"
      >
        <template #icon><Waypoints :size="14" /></template>
      </Button>
    </span>
    <span v-tooltip.left="'Reset layout'" class="flex">
      <Button
        class="pointer-button"
        variant="text"
        severity="secondary"
        size="small"
        aria-label="Reset layout"
        :disabled="!canResetLayout"
        @click="emit('resetLayout')"
      >
        <template #icon>
          <LayoutGrid :size="14" />
        </template>
      </Button>
    </span>
    <span v-tooltip.left="'Full screen'" class="flex">
      <Button
        class="pointer-button"
        variant="text"
        severity="secondary"
        size="small"
        aria-label="Full screen"
        @click="emit('fullScreen')"
      >
        <template #icon><Maximize2 :size="14" /></template>
      </Button>
    </span>
  </div>
</template>

<script setup lang="ts">
import type {
  NotebooksCanvasToolbarEmits,
  NotebooksCanvasToolbarProps,
} from '@/components/notebooks/notebooks.interface'
import { computed } from 'vue'
import { Button } from 'primevue'
import { LayoutGrid, Maximize2, Waypoints } from '@lucide/vue'
import UiZoom from '@/components/ui/UiZoom.vue'

defineProps<NotebooksCanvasToolbarProps>()

const emit = defineEmits<NotebooksCanvasToolbarEmits>()

const zoom = defineModel<string>('zoom', { required: true })

const showAllConnections = defineModel<boolean>('showAllConnections', { required: true })
const connectionsLabel = computed(() =>
  showAllConnections.value ? 'Hide all connections' : 'Show all connections',
)
</script>

<style scoped>
@reference "@/assets/css/index.css";

.toolbar {
  @apply bottom-4 right-4 absolute z-5 bg-(--p-card-background) shadow-(--p-card-shadow) p-2 rounded-lg flex flex-col items-center gap-2;
}
.pointer-button--on {
  color: var(--p-primary-color) !important;
  background-color: var(--p-highlight-background) !important;
}
.pointer-button {
  @apply p-1! w-auto! h-auto!;
}
</style>
