<template>
  <div
    class="card"
    :class="{
      'card--running': live?.kind === 'running',
      'card--queued': live?.kind === 'queued',
      'card--agent': live?.kind === 'agent' && live.active,
      'card--held': live?.kind === 'agent' && !live.active,
    }"
    :data-live="live?.kind ?? null"
    :style="live?.kind === 'agent' ? { '--agent-color': live.color } : undefined"
  >
    <NotebookCellHeader :title="title" :icon="icon" :cost-seconds="costSeconds" :cell="cell" />
    <div
      v-if="live?.kind === 'agent' && !live.active"
      class="held-note"
      role="status"
      :title="lockHint"
    >
      <Lock :size="12" class="shrink-0" />
      <span class="truncate">Held by {{ live.label }}</span>
    </div>
    <div
      v-else-if="live"
      class="live-strip"
      :class="`live-strip--${live.kind}`"
      role="status"
      :title="lockHint"
    >
      <LoaderCircle
        v-if="live.kind === 'running' || (live.kind === 'agent' && live.inCall)"
        :size="14"
        class="animate-spin shrink-0"
      />
      <Lock v-else-if="live.kind === 'agent'" :size="14" class="shrink-0" />
      <Clock v-else :size="14" class="shrink-0" />
      <span class="truncate">{{ liveLabel }}</span>
    </div>
    <div class="py-4 live-body nowheel">
      <slot>
        <LuiAccordion v-model="activePanels" :items="panels" multiple lazy>
          <template #default="{ item }">
            <NotebookNote v-if="item.value === 'note'" :slug="cell.slug" />
            <NotebookCode v-else-if="item.value === 'code'" :slug="cell.slug" full-height />
            <NotebookLogs v-else-if="item.value === 'logs'" :slug="cell.slug" />
            <NotebookOutput v-else-if="'name' in item" :slug="cell.slug" :name="item.name" />
          </template>
        </LuiAccordion>
      </slot>
    </div>
    <NotebookCellFooter :state="state" :causes="causes" :reused="reused" :cell="cell" />
  </div>
</template>

<script setup lang="ts">
import type { NotebookCellProps } from '@/components/notebooks/cell/cell.interface'
import { computed, ref } from 'vue'
import { LuiAccordion } from '@luml/lui'
import { Clock, LoaderCircle, Lock } from '@lucide/vue'
import { useFlowStore } from '@/store/flow'
import { agentToolVerb } from '@/components/notebooks/cell/cell.const'
import { capitalize } from '@/helpers/string'
import NotebookCellHeader from '@/components/notebooks/cell/NotebookCellHeader.vue'
import NotebookCellFooter from '@/components/notebooks/cell/NotebookCellFooter.vue'
import NotebookOutput from '@/components/notebooks/cell/NotebookOutput.vue'
import NotebookCode from '@/components/notebooks/cell/NotebookCode.vue'
import NotebookLogs from '@/components/notebooks/cell/NotebookLogs.vue'
import NotebookNote from '@/components/notebooks/cell/NotebookNote.vue'

const props = defineProps<NotebookCellProps>()

const flowStore = useFlowStore()

// A note reads as prose; its source stays one click away for editing.
const activePanels = ref<string[]>([props.cell.note ? 'note' : 'code'])

const live = computed(() => flowStore.cellLiveStates[props.cell.slug] ?? null)

const liveLabel = computed(() => {
  const state = live.value
  if (!state) return ''
  if (state.kind === 'running') return 'Running…'
  if (state.kind === 'queued') return 'Queued'
  if (state.inCall && state.tool) {
    return `${state.label} is ${agentToolVerb(state.tool)} this cell…`
  }
  return `${state.label} is working on this cell`
})

const lockHint = computed(() => {
  const state = live.value
  if (state?.kind !== 'agent') return undefined
  return `Other agents can't change or run this cell until ${state.label} moves to another cell, disconnects, or leaves it alone for ${Math.round(flowStore.claimIdleMinutes)} minutes.`
})

const panels = computed(() => [
  ...(props.cell.note ? [{ value: 'note', label: 'Note' }] : []),
  { value: 'code', label: 'Code' },
  { value: 'logs', label: 'Logs' },
  ...Object.keys(props.cell.kinds).map((name) => ({
    value: 'output:' + name,
    label: capitalize(name),
    name,
  })),
])
</script>

<style scoped>
@reference "@/assets/css/index.css";

.card {
  @apply bg-(--p-card-background) border border-surface rounded-lg overflow-hidden p-5 shadow-(--p-card-shadow) relative transition-colors flex flex-col;
}
.live-body {
  --p-accordion-header-background: transparent;
  --p-accordion-header-active-background: transparent;
  --p-accordion-header-hover-background: transparent;
  --p-accordion-content-background: transparent;
  --p-tabs-tablist-background: transparent;
  @apply min-h-0 flex-1 overflow-y-auto;
}
.card--running {
  @apply border-primary;
}
.card--running::before {
  content: '';
  @apply absolute top-0 left-0 h-0.5 w-1/3 bg-primary rounded-full;
  animation: live-sweep 1.4s ease-in-out infinite;
}
.card--queued {
  @apply border-dashed;
}
.card--agent {
  border-color: var(--agent-color);
}
.card--agent .live-body {
  @apply opacity-60;
}
.card--held {
  border-color: color-mix(in srgb, var(--agent-color) 45%, var(--p-content-border-color));
}
.held-note {
  @apply flex items-center gap-1.5 mt-2 text-xs text-muted-color;
}
.held-note :deep(svg) {
  color: var(--agent-color);
}
.card--running .live-body {
  @apply opacity-80;
}
.live-strip {
  @apply flex items-center gap-2 mt-3 px-3 py-1.5 rounded-md text-sm;
}
.live-strip--running {
  @apply bg-(--p-highlight-background) text-(--p-highlight-color);
}
.live-strip--queued {
  @apply bg-(--p-content-hover-background) text-muted-color;
}
.live-strip--agent {
  color: var(--agent-color);
  background: color-mix(in srgb, var(--agent-color) 12%, transparent);
}
@keyframes live-sweep {
  0% {
    transform: translateX(-100%);
  }
  100% {
    transform: translateX(300%);
  }
}
</style>
