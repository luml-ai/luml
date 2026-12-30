<template>
  <div class="unsaved-row" role="status">
    <div class="unsaved-left">
      <PencilLine :size="14" class="state-icon" />
      <h3 class="state-label">Unsaved changes</h3>
      <span class="dot" aria-hidden="true">·</span>
      <button type="button" class="discard">Discard</button>
    </div>
    <Button
      v-if="run"
      variant="outlined"
      severity="secondary"
      class="run-button"
      :aria-label="`Save and run ${slug}`"
      title="Save and run"
      :loading="running"
      :disabled="running"
    >
      <template #icon>
        <Play :size="14" />
      </template>
    </Button>
  </div>
</template>

<script setup lang="ts">
import { PencilLine, Play } from 'lucide-vue-next'
import { Button } from '@/ui'

// Takes the place of the cell's state row (`NotebookCellFooter`) while the code differs from
// the saved code: the cell's own state comes back once the code is saved or discarded.
type Props = {
  slug: string
  /** Canvas card: the Run button of the state row, as for an out-of-date cell; it saves, then
   *  runs. The notebook view has Run beside the code instead. */
  run?: boolean
  running?: boolean
}

withDefaults(defineProps<Props>(), { run: false, running: false })
</script>

<style scoped>
.unsaved-row {
  display: flex;
  align-items: center;
  justify-content: space-between;
  gap: 1rem;
}
.unsaved-left {
  display: flex;
  align-items: center;
  gap: 0.375rem;
  min-width: 0;
}
.state-icon {
  flex-shrink: 0;
  color: var(--p-button-text-secondary-color);
}
.state-label {
  margin: 0;
}
.dot {
  color: var(--p-text-muted-color);
}
.discard {
  font-size: 0.875rem;
  color: var(--p-text-muted-color);
  cursor: pointer;
  background: none;
  border: 0;
  padding: 0;
  transition: color 0.15s;
}
.discard:hover {
  color: var(--p-primary-color);
}
.run-button {
  padding: 0;
  width: 2.5rem;
  height: 2.5rem;
}
</style>
