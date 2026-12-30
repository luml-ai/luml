<template>
  <div ref="frame" class="relative">
    <NotebookCell
      class="cell-node"
      :class="{ 'border-primary!': isSelected, 'cell-node--sized': size }"
      :style="{
        width: (size?.width ?? cardWidth(cell, widePreview)) + 'px',
        height: size && size.height + 'px',
      }"
      :title="asset.name"
      :icon="NOTEBOOK_ASSET_ICONS[asset.type]"
      :cost-seconds="cell.cost_seconds"
      :state="cell.state"
      :causes="cell.causes"
      :reused="cell.reused"
      :cell="cell"
    >
      <NotebookCellTabs v-model="activeTab" :tabs="tabs" class="mb-3 shrink-0" />
      <NotebookNote v-if="activeTab === NOTE_TAB_ID" :slug="cell.slug" />
      <NotebookCode v-else-if="activeTab === CODE_TAB_ID" canvas :slug="cell.slug" />
      <NotebookLogs v-else-if="activeTab === LOGS_TAB_ID" :slug="cell.slug" />
      <CellOutputTabContent
        v-else
        :content="content"
        compact
        :fill="!!size"
        :slug="cell.slug"
        :output="outputOfTab(activeTab)"
      />
    </NotebookCell>
    <div
      class="resize-handle nodrag nopan"
      role="separator"
      aria-label="Resize cell"
      title="Drag to resize · double-click to reset"
      @pointerdown.stop.prevent="startResize"
      @pointermove="resize"
      @lostpointercapture="drag = null"
      @click.stop
      @dblclick.stop="store.canvasSizes.delete(cell.slug)"
    />
  </div>
</template>

<script setup lang="ts">
import type { NotebookCellNodeProps } from '@/components/notebooks/cell/cell.interface'
import { computed, ref, toRef, useTemplateRef, watch } from 'vue'
import { useVueFlow } from '@vue-flow/core'
import { useFlowStore } from '@/store/flow'
import { cardWidth } from '../canvas.helpers'
import { hasChart, previewSections } from './preview/preview.helpers'
import { NOTEBOOK_ASSET_ICONS } from '@/components/notebooks/notebooks.const'
import NotebookCell from '@/components/notebooks/cell/NotebookCell.vue'
import NotebookCellTabs from '@/components/notebooks/cell/NotebookCellTabs.vue'
import NotebookCode from '@/components/notebooks/cell/NotebookCode.vue'
import NotebookLogs from '@/components/notebooks/cell/NotebookLogs.vue'
import NotebookNote from '@/components/notebooks/cell/NotebookNote.vue'
import CellOutputTabContent from '@/components/notebooks/cell/preview/CellOutputTabContent.vue'
import {
  CODE_TAB_ID,
  LOGS_TAB_ID,
  NOTE_TAB_ID,
  outputOfTab,
  useCellTabs,
} from '@/composables/useCellTabs'

const props = defineProps<NotebookCellNodeProps>()

const { tabs, activeTab, content } = useCellTabs(toRef(props, 'cell'))
const store = useFlowStore()
const size = computed(() => store.canvasSizes.get(props.cell.slug))
// A generic asset can also render as a chart or table. Remember that across
// tabs until the cell produces a different result.
const widePreview = ref(false)
watch(
  () => props.cell.mat_id,
  () => {
    widePreview.value = false
  },
)
watch(content, (preview) => {
  if (preview.status !== 'ready' || widePreview.value) return
  const sections = previewSections(preview.blocks)
  widePreview.value = hasChart(sections) || sections.some((section) => section.kind === 'table')
})

const frame = useTemplateRef('frame')
const { viewport } = useVueFlow()
let drag: { x: number; y: number; width: number; height: number } | null = null

function startResize(event: PointerEvent) {
  if (event.button !== 0 || !frame.value) return
  const handle = event.currentTarget as HTMLElement
  handle.setPointerCapture(event.pointerId)
  drag = {
    x: event.clientX,
    y: event.clientY,
    width: frame.value.offsetWidth,
    height: frame.value.offsetHeight,
  }
}

function resize(event: PointerEvent) {
  if (!drag || !(event.currentTarget as HTMLElement).hasPointerCapture(event.pointerId)) return
  const zoom = viewport.value.zoom
  store.canvasSizes.set(props.cell.slug, {
    width: Math.max(320, Math.round(drag.width + (event.clientX - drag.x) / zoom)),
    height: Math.max(200, Math.round(drag.height + (event.clientY - drag.y) / zoom)),
  })
}
</script>

<style scoped>
@reference "@/assets/css/index.css";

.cell-node.card {
  @apply min-h-[428px] max-h-[620px] p-3;
}
.cell-node.cell-node--sized {
  @apply min-h-0 max-h-none;
}
.cell-node :deep(.live-body) {
  @apply py-3 flex-auto;
}
.cell-node--sized :deep(.live-body) {
  @apply flex flex-col;
}
.cell-node :deep(.log-output) {
  @apply max-h-none overflow-visible;
}
.resize-handle {
  @apply absolute bottom-0 right-0 size-4 rounded-br-lg touch-none cursor-nwse-resize opacity-80;
  background: linear-gradient(135deg, transparent 50%, var(--p-surface-300) 50%);
}
.resize-handle:hover {
  background: linear-gradient(135deg, transparent 50%, var(--p-surface-400) 50%);
  opacity: 1;
}
</style>
