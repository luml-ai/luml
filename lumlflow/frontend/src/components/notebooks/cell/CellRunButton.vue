<template>
  <Button
    v-tooltip.top="label"
    :aria-label="
      toolbar ? 'Run cell' : `${running ? 'Running' : dirty ? 'Save and run' : 'Run'} ${slug}`
    "
    :title="label"
    :variant="footer ? 'outlined' : 'text'"
    severity="secondary"
    class="nodrag shrink-0"
    :class="footer ? 'p-0! w-10 h-10' : { 'code-run': !toolbar, dirty }"
    :disabled="running || store.savingCells.has(slug) || !!store.cellLiveStates[slug]"
    @click="store.runCell(slug)"
  >
    <template #icon>
      <LoaderCircle v-if="running" :size="14" class="animate-spin" />
      <Play v-else :size="toolbar ? 16 : 14" />
    </template>
  </Button>
</template>

<script setup lang="ts">
import { computed } from 'vue'
import { Button } from 'primevue'
import { LoaderCircle, Play } from '@lucide/vue'
import { useFlowStore } from '@/store/flow'

const props = defineProps<{ slug: string; footer?: boolean; toolbar?: boolean }>()
const store = useFlowStore()
const dirty = computed(() => store.drafts.has(props.slug))
const running = computed(
  () => store.runningCells.has(props.slug) || store.cellLiveStates[props.slug]?.kind === 'running',
)
const label = computed(() =>
  running.value ? 'Running…' : dirty.value ? 'Save and run' : 'Run cell',
)
</script>

<style scoped>
.code-run {
  border-radius: 50%;
  width: 1.75rem;
  height: 1.75rem;
  padding: 0;
  color: var(--p-text-muted-color);
  border: 1px solid transparent;
}
.code-run:hover,
.p-button.dirty {
  color: var(--p-primary-color);
  border-color: var(--p-content-border-color);
}
.code-run:hover {
  background: var(--p-content-hover-background);
}
.code-run:disabled {
  color: var(--p-primary-color);
}
</style>
