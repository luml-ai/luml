<template>
  <div ref="wrapperRef" class="wrapper" @click.self="flowStore.selectCell(null)">
    <NotebookCell
      v-for="cell in cells"
      :key="cell.asset.id"
      :ref="(el) => setCellRef(cell.asset.id, el)"
      class="doc-cell"
      :class="[
        `doc-cell--${cell.state}`,
        { 'doc-cell--selected': cell.slug === flowStore.selectedCellId },
      ]"
      :title="cell.asset.name"
      :icon="NOTEBOOK_ASSET_ICONS[cell.asset.type]"
      :cost-seconds="cell.cost_seconds"
      :state="cell.state"
      :causes="cell.causes"
      :reused="cell.reused"
      :cell="cell"
      @click="flowStore.selectCell(cell.asset.id, { reveal: false })"
    />
  </div>
</template>

<script setup lang="ts">
import { computed, nextTick, onBeforeUnmount, ref, watch } from 'vue'
import { NOTEBOOK_ASSET_ICONS } from '@/components/notebooks/notebooks.const'
import { useFlowStore } from '@/store/flow'
import NotebookCell from '@/components/notebooks/cell/NotebookCell.vue'

const flowStore = useFlowStore()

const cells = computed(() => {
  const bySlug = new Map(flowStore.cells.map((cell) => [cell.slug, cell]))
  return flowStore.notebookCells.flatMap((asset) => {
    const cell = bySlug.get(asset.id)
    return cell ? [{ asset, ...cell }] : []
  })
})

const wrapperRef = ref<HTMLElement | null>(null)
const cellRefs = new Map<string, HTMLElement>()

function setCellRef(id: string, el: unknown) {
  if (el && typeof el === 'object' && '$el' in el) {
    cellRefs.set(id, (el as { $el: HTMLElement }).$el)
  } else {
    cellRefs.delete(id)
  }
}

// Cells above the revealed one keep growing for a moment after it is scrolled
// to (code editors, tables and charts render late), which pushed it out of
// view. Hold it at the top while they settle; the user's own scroll lets go.
const SETTLE_MS = 1500
let releaseAnchor: (() => void) | null = null

function scrollToCell(wrapper: HTMLElement, cellEl: HTMLElement, behavior: ScrollBehavior) {
  const offset = cellEl.getBoundingClientRect().top - wrapper.getBoundingClientRect().top
  if (Math.abs(offset) < 1) return
  wrapper.scrollTo({ top: wrapper.scrollTop + offset, behavior })
}

function anchorCell(wrapper: HTMLElement, cellEl: HTMLElement) {
  releaseAnchor?.()
  const observer = new ResizeObserver(() => scrollToCell(wrapper, cellEl, 'auto'))
  for (const child of wrapper.children) observer.observe(child)
  const release = () => {
    observer.disconnect()
    clearTimeout(timer)
    for (const event of USER_SCROLL_EVENTS) wrapper.removeEventListener(event, release)
    if (releaseAnchor === release) releaseAnchor = null
  }
  const timer = setTimeout(release, SETTLE_MS)
  for (const event of USER_SCROLL_EVENTS) {
    wrapper.addEventListener(event, release, { passive: true, once: true })
  }
  releaseAnchor = release
}

const USER_SCROLL_EVENTS = ['wheel', 'touchstart', 'keydown', 'mousedown'] as const

onBeforeUnmount(() => releaseAnchor?.())

function revealCell(id: string) {
  const wrapper = wrapperRef.value
  const cellEl = cellRefs.get(id)
  if (!wrapper || !cellEl) return
  scrollToCell(wrapper, cellEl, 'smooth')
  anchorCell(wrapper, cellEl)
  cellEl.animate?.(
    [
      { outline: '3px solid var(--p-primary-color)', outlineOffset: '-3px' },
      { outline: '3px solid transparent', outlineOffset: '-3px' },
    ],
    { duration: 1200, easing: 'ease-out' },
  )
}

watch(
  () => flowStore.revealedCell,
  async (request) => {
    if (!request) return
    await nextTick()
    revealCell(request.id)
    flowStore.clearRevealedCell()
  },
  { immediate: true },
)
</script>

<style scoped>
@reference "@/assets/css/index.css";

.wrapper {
  @apply flex-1 min-h-0 overflow-y-auto rounded-lg border border-surface bg-(--p-card-background) py-[8px];
  scrollbar-gutter: stable;
}
.wrapper .doc-cell {
  background: transparent;
  border: 0;
  border-left: 3px solid transparent;
  border-radius: 0;
  box-shadow: none;
  padding: 8px 12px 8px 40px;
  overflow: clip;
}
.wrapper .doc-cell + .doc-cell {
  border-top: 1px solid var(--p-content-border-color);
  margin-top: 8px;
}
.doc-cell::after {
  content: '';
  position: absolute;
  left: 16px;
  top: 17px;
  width: 8px;
  height: 8px;
  border-radius: 50%;
  background: var(--p-badge-success-background);
}
.wrapper .doc-cell--unsynced {
  border-left-color: var(--p-badge-warn-background);
}
.doc-cell--unsynced::after {
  background: var(--p-badge-warn-background);
}
.wrapper .doc-cell--failed {
  border-left-color: var(--p-badge-danger-background);
}
.doc-cell--failed::after {
  background: var(--p-badge-danger-background);
}
.doc-cell--unmaterialized::after {
  background: transparent;
  border: 1px dashed var(--p-text-muted-color);
}
.wrapper .doc-cell--selected {
  border-left-color: var(--p-primary-color);
}
</style>
