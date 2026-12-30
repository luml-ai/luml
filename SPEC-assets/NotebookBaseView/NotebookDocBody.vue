<template>
  <div class="doc-body">
    <template v-if="note !== null">
      <NotebookNote :text="note" />
      <button class="doc-link" type="button">{{ sourceOpen ? 'Hide source' : 'Edit source' }}</button>
      <NotebookRunnableCode v-if="sourceOpen" :slug="cell.slug" :source="cell.source" gutter />
    </template>
    <template v-else>
      <NotebookRunnableCode
        :slug="cell.slug"
        :source="draft?.source ?? cell.source"
        gutter
        :running="running"
        :dirty="!!draft"
        :changed-lines="draft?.changedLines"
      />
      <!-- In the notebook the state row sits right under the code, where the person types. -->
      <UnsavedStateRow v-if="draft" class="doc-unsaved" :slug="cell.slug" />
      <div v-if="outputs.length" class="doc-out">
        <div v-if="outputs.length > 1" class="doc-tabs" role="tablist">
          <button
            v-for="output in outputs"
            :key="output.name"
            type="button"
            role="tab"
            class="doc-tab"
            :class="{ 'doc-tab--active': output.name === activeOutput }"
            :aria-selected="output.name === activeOutput"
            @click="selectedOutput = output.name"
          >
            {{ output.label }}
          </button>
        </div>
        <div v-else class="doc-out-label">{{ outputs[0]?.label }}</div>
        <p v-if="cell.state === 'unmaterialized'" class="doc-empty">No result yet: run the cell to see it here</p>
        <CellTable v-else-if="activeTable" :key="`table-${activeOutput}`" :block="activeTable" />
        <NotebookOutput v-else-if="activeOutput" :key="activeOutput" :content="outputContent(cell, activeOutput)" />
      </div>
      <button class="doc-link" type="button">{{ logsOpen ? 'Hide logs' : 'Logs' }}</button>
      <NotebookLogs v-if="logsOpen" :logs="cell.logs" />
    </template>
  </div>
</template>

<script setup lang="ts">
import { computed, ref } from 'vue'
import NotebookLogs from '@/blocks/NotebookCell/NotebookLogs.vue'
import NotebookOutput from '@/blocks/NotebookCell/NotebookOutput.vue'
import { cellOutputs, outputContent, type NotebookCellData } from '@/blocks/NotebookCell/cell'
import NotebookRunnableCode from '../NotebookRunnableCode/NotebookRunnableCode.vue'
import UnsavedStateRow from '../NotebookRunnableCode/UnsavedStateRow.vue'
import type { CodeDraft } from '../fixtures'
import NotebookNote from './NotebookNote.vue'
import CellTable from '../CellTable/CellTable.vue'
import { singleTable } from '../CellTable/table'

type Props = {
  cell: NotebookCellData
  /** The markdown of a note cell; the app reads `cell.note`. */
  note?: string | null
  running?: boolean
  /** The code was changed and not saved: the draft is shown in the editor. */
  draft?: CodeDraft | null
  /** "Edit source" of a note cell was clicked. */
  sourceOpen?: boolean
  /** "Logs" was clicked. */
  logsOpen?: boolean
}

const props = withDefaults(defineProps<Props>(), { note: null, running: false, draft: null, sourceOpen: false, logsOpen: false })

const selectedOutput = ref<string | null>(null)
const outputs = computed(() => cellOutputs(props.cell))

// The primary output opens first; a tab the user picked stays while it exists.
const activeOutput = computed(() => {
  const names = outputs.value.map((output) => output.name)
  if (selectedOutput.value && names.includes(selectedOutput.value)) return selectedOutput.value
  if (props.cell.primary && names.includes(props.cell.primary)) return props.cell.primary
  return names[0] ?? null
})

// An output that is one table shows six rows, each two lines high.
const activeTable = computed(() => (activeOutput.value ? singleTable(outputContent(props.cell, activeOutput.value)) : null))
</script>

<style scoped>
.doc-body {
  display: flex;
  flex-direction: column;
  gap: 0.5rem;
}
.doc-out {
  padding-top: 0.25rem;
  max-width: 100%;
  overflow-x: auto;
}
.doc-out-label {
  font-size: 0.75rem;
  color: var(--p-text-muted-color);
  margin-bottom: 0.25rem;
}
.doc-tabs {
  display: flex;
  gap: 1rem;
  margin-bottom: 0.5rem;
  border-bottom: 1px solid var(--p-content-border-color);
}
.doc-tab {
  font-size: 0.875rem;
  color: var(--p-text-muted-color);
  padding: 0 0 0.375rem;
  cursor: pointer;
  background: none;
  border: 0;
  border-bottom: 2px solid transparent;
  margin-bottom: -1px;
  transition: color 0.15s;
}
.doc-tab:hover {
  color: var(--p-text-color);
}
.doc-tab--active {
  color: var(--p-primary-color);
  border-bottom-color: var(--p-primary-color);
}
.doc-empty {
  font-size: 0.875rem;
  color: var(--p-text-muted-color);
}
.doc-link {
  align-self: flex-start;
  font-size: 0.75rem;
  color: var(--p-text-muted-color);
  cursor: pointer;
  background: none;
  border: 0;
  padding: 0;
  transition: color 0.15s;
}
.doc-unsaved {
  font-size: 12px;
}
.doc-unsaved :deep(.discard) {
  font-size: 12px;
}
.doc-link:hover {
  color: var(--p-primary-color);
}
</style>
