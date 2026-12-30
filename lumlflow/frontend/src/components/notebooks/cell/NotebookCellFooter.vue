<template>
  <footer class="footer" :class="{ 'notebook-footer': notebook, failed: state === 'failed' }">
    <div class="footer-left">
      <component :is="stateIcon" :size="14" class="state-icon mt-1" />
      <div>
        <h3 class="state-label mb-1">{{ stateLabel }}</h3>
        <div v-if="subtitle" class="text-sm text-muted-color">{{ subtitle }}</div>
        <div v-if="waiting" class="waiting text-sm" role="note">{{ waiting }}</div>
      </div>
    </div>
    <CellRunButton v-if="!notebook && state !== 'synced'" :slug="cell.slug" footer />
  </footer>
</template>

<script setup lang="ts">
import type { NotebookCellFooterProps } from '@/components/notebooks/cell/cell.interface'
import { computed } from 'vue'
import CellRunButton from './CellRunButton.vue'
import { useFlowStore } from '@/store/flow'
import { CELL_STATE_ICONS, CELL_STATE_LABELS } from '@/components/notebooks/cell/cell.const'
import { autoDeclinedText } from '@/components/notebooks/cell/autoDeclined'

const props = defineProps<NotebookCellFooterProps>()

const flowStore = useFlowStore()

const stateLabel = computed(() => CELL_STATE_LABELS[props.state])
const stateIcon = computed(() => CELL_STATE_ICONS[props.state])
const subtitle = computed(() => {
  if (props.causes.length > 0) return props.causes.join(' · ')
  return props.reused ? 'Reused from cache' : ''
})

const waiting = computed(() =>
  props.state === 'synced'
    ? ''
    : autoDeclinedText(props.cell.auto_declined, flowStore.autoThresholdSeconds),
)
</script>

<style scoped>
@reference "@/assets/css/index.css";

.footer {
  @apply flex items-center justify-between gap-4 shrink-0;
}
.footer-left {
  @apply flex items-start gap-1 min-w-0;
}
.state-icon {
  color: var(--p-button-text-secondary-color);
}
.failed .state-label,
.failed .state-icon {
  color: var(--p-message-error-color);
}
.notebook-footer {
  margin-top: 8px;
}
.notebook-footer .state-label {
  margin: 0;
  font-size: 12px;
}
.waiting {
  @apply mt-1 text-(--p-message-warn-color) wrap-break-word;
}
</style>
