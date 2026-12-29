<template>
  <div class="toolbar">
    <UiZoom
      v-model="zoom"
      :align="'vertical'"
      @zoom-in="emit('zoomIn')"
      @zoom-out="emit('zoomOut')"
      @zoom-change="(value) => emit('zoomChange', value)"
    />
    <div class="pointers">
      <LuiButton
        class="pointer-button"
        variant="text"
        :severity="cursorMode === 'hand' ? 'primary' : 'secondary'"
        aria-label="Pan canvas"
        :aria-pressed="cursorMode === 'hand'"
        size="small"
        @click="cursorMode = 'hand'"
      >
        <template #icon>
          <Pointer :size="14" />
        </template>
      </LuiButton>
      <LuiButton
        class="pointer-button"
        variant="text"
        :severity="cursorMode === 'pointer' ? 'primary' : 'secondary'"
        aria-label="Select cells"
        :aria-pressed="cursorMode === 'pointer'"
        size="small"
        @click="cursorMode = 'pointer'"
      >
        <template #icon>
          <MousePointer2 :size="14" />
        </template>
      </LuiButton>
    </div>
    <span v-tooltip.left="'Reset layout'" class="flex">
      <LuiButton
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
      </LuiButton>
    </span>
  </div>
</template>

<script setup lang="ts">
import type {
  NotebooksCanvasToolbarEmits,
  NotebooksCanvasToolbarProps,
} from '@/components/notebooks/notebooks.interface'
import { computed, ref, watch } from 'vue'
import { useVueFlow } from '@vue-flow/core'
import { LuiButton } from '@luml/lui'
import { LayoutGrid, Pointer, MousePointer2 } from '@lucide/vue'
import UiZoom from '@/components/ui/UiZoom.vue'

defineProps<NotebooksCanvasToolbarProps>()

const emit = defineEmits<NotebooksCanvasToolbarEmits>()

const zoom = defineModel<string>('zoom', { required: true })

const { panOnDrag } = useVueFlow()

const cursorMode = ref<'pointer' | 'hand'>('pointer')
const isViewportLocked = computed(() => cursorMode.value === 'pointer')

watch(
  isViewportLocked,
  (val) => {
    panOnDrag.value = !val
  },
  { immediate: true },
)
</script>

<style scoped>
@reference "@/assets/css/index.css";

.toolbar {
  @apply bottom-4 right-4 absolute bg-(--p-card-background) shadow-(--p-card-shadow) p-2 rounded-lg flex flex-col items-center gap-2;
}
.pointers {
  @apply flex flex-col items-center gap-1.5;
}
.pointer-button {
  @apply p-1! w-auto! h-auto!;
}
</style>
