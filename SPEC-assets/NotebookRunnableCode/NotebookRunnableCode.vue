<template>
  <div class="runnable" :class="{ 'runnable--gutter': gutter }">
    <div class="run-rail">
      <button
        type="button"
        class="code-run"
        :class="{ 'code-run--dirty': dirty }"
        :aria-label="running ? `Running ${slug}` : dirty ? `Save and run ${slug}` : `Run ${slug}`"
        :title="running ? 'Running…' : dirty ? 'Save and run' : 'Run cell'"
        :disabled="running"
      >
        <LoaderCircle v-if="running" :size="14" class="spin" />
        <Play v-else :size="14" />
      </button>
    </div>
    <div class="runnable-code">
      <UiCodeEditor
        :model-value="source"
        :changed-lines="dirty ? changedLines : []"
        :aria-label="`source of ${slug}`"
        max-height="none"
      />
    </div>
  </div>
</template>

<script setup lang="ts">
import { LoaderCircle, Play } from 'lucide-vue-next'
import UiCodeEditor from './UiCodeEditor.vue'

type Props = {
  slug: string
  source: string
  /** Notebook view: the Run button sits in the cell's left margin, not beside the code. */
  gutter?: boolean
  /** The code differs from the saved code: the changed lines are marked by the line numbers
   *  and Run saves the code, then runs the cell. The state row says "Unsaved changes". */
  dirty?: boolean
  /** The lines that differ from the saved code, counted from 1. */
  changedLines?: number[]
  /** The cell is running: the button spins and is disabled. */
  running?: boolean
}

withDefaults(defineProps<Props>(), { gutter: false, dirty: false, changedLines: () => [], running: false })
</script>

<style scoped>
.runnable {
  position: relative;
  display: flex;
  gap: 0.375rem;
  min-width: 0;
}
.runnable-code {
  flex: 1 1 0%;
  min-width: 0;
}
/* A rail as tall as the code: the button sticks to the top of the view while the code
   scrolls past, so it stays in reach on long cells. */
.run-rail {
  flex-shrink: 0;
  width: 1.75rem;
  padding-top: 0.25rem;
}
.runnable--gutter .run-rail {
  position: absolute;
  top: 0;
  bottom: 0;
  left: -2.125rem;
}
.code-run {
  position: sticky;
  top: 0.5rem;
  width: 1.75rem;
  height: 1.75rem;
  border-radius: 9999px;
  display: flex;
  align-items: center;
  justify-content: center;
  cursor: pointer;
  color: var(--p-text-muted-color);
  background: transparent;
  border: 1px solid transparent;
  transition:
    color 0.15s,
    border-color 0.15s,
    background-color 0.15s;
}
.code-run:hover {
  color: var(--p-primary-color);
  border-color: var(--p-content-border-color);
  background-color: var(--p-content-hover-background);
}
.code-run:disabled {
  cursor: default;
  color: var(--p-primary-color);
}
/* Unsaved: Run is the next step (it saves, then runs), so it shows without a hover. */
.code-run--dirty {
  color: var(--p-primary-color);
  border-color: var(--p-content-border-color);
}
.spin {
  animation: spin 1s linear infinite;
}
@keyframes spin {
  to {
    transform: rotate(360deg);
  }
}
</style>
