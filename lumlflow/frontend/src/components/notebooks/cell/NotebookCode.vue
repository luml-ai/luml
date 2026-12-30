<template>
  <p v-if="isLoading && !draft" class="text-sm text-muted-color">Loading code…</p>
  <div v-else-if="draft || saved" class="flex flex-col gap-2 nowheel nodrag min-w-0">
    <div class="runnable" :class="{ 'runnable--gutter': gutter }">
      <div class="run-rail">
        <div class="sticky top-2 flex flex-col gap-1">
          <CellRunButton :slug="slug" />
          <Button
            v-tooltip.top="'Copy code'"
            text
            rounded
            severity="secondary"
            class="p-0! w-7! h-7!"
            aria-label="Copy code"
            @click="store.copyCellCode(slug)"
          >
            <template #icon><Copy :size="14" /></template>
          </Button>
        </div>
      </div>
      <UiCodeEditor
        class="flex-1"
        :model-value="draft?.source ?? saved!.source"
        :changed-lines="changedLines"
        :aria-label="`source of ${slug}`"
        :readonly="locked"
        max-height="none"
        @update:model-value="store.setDraft(slug, $event)"
      />
    </div>
    <UnsavedStateRow v-if="draft && !canvas" :slug="slug" :class="{ 'doc-unsaved': gutter }" />
  </div>
</template>

<script setup lang="ts">
import type { NotebookCodeProps } from './cell.interface'
import { computed } from 'vue'
import { Button, useToast } from 'primevue'
import { Copy } from '@lucide/vue'
import { diffArrays } from 'diff'
import { errorToast } from '@/toasts'
import { useFlowStore } from '@/store/flow'
import { useCellPanelPayload } from '@/composables/useCellPanelPayload'
import UiCodeEditor from '@/components/ui/code-editor/UiCodeEditor.vue'
import CellRunButton from './CellRunButton.vue'
import UnsavedStateRow from './UnsavedStateRow.vue'

const props = defineProps<NotebookCodeProps>()
const store = useFlowStore()
const toast = useToast()
const draft = computed(() => store.drafts.get(props.slug))
const saved = computed(() => store.savedCellSource(props.slug))
const locked = computed(
  () =>
    !!store.cellLiveStates[props.slug] ||
    store.runningCells.has(props.slug) ||
    store.isSwitchingBranch,
)

const { isLoading } = useCellPanelPayload({
  slug: () => props.slug,
  follows: (cell) => cell.changed_step,
  fetch: async () => ({
    previous: store.sources.get(props.slug),
    loaded: await store.fetchCellSource(props.slug),
  }),
  onLoaded: ({ previous, loaded }) => {
    // A save or another open editor may have updated this cell during the read.
    if (store.sources.get(props.slug) === previous) store.sources.set(props.slug, loaded)
  },
  onFailed: (error) => toast.add(errorToast(error, 'Failed to load code')),
})

const changedLines = computed(() => {
  if (!draft.value) return []
  const before = draft.value.original.split(/\r\n?|\n/)
  const after = draft.value.source.split(/\r\n?|\n/)
  const changes = diffArrays(before, after)
  const lines = new Set<number>()
  let line = 1
  for (const change of changes) {
    if (change.removed) {
      lines.add(Math.min(line, after.length))
      continue
    }
    if (change.added) {
      for (let i = 0; i < change.count; i++) lines.add(line + i)
    }
    line += change.count
  }
  return [...lines]
})
</script>

<style scoped>
.runnable {
  position: relative;
  display: flex;
  gap: 0.375rem;
  min-width: 0;
}
.run-rail {
  flex-shrink: 0;
  width: 1.75rem;
  padding-top: 0.25rem;
}
.runnable--gutter {
  min-height: 4.25rem;
}
.runnable--gutter .run-rail {
  position: absolute;
  inset: 0 auto 0 -2.125rem;
}
.doc-unsaved :deep([role='status']),
.doc-unsaved :deep([role='status'] button) {
  font-size: 12px;
}
</style>
