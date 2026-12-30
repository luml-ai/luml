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
    <NotebookCellHeader
      :notebook="!$slots.default"
      :title="title"
      :icon="icon"
      :cost-seconds="costSeconds"
      :cell="cell"
    />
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
    <div class="live-body nowheel" :class="$slots.default ? 'py-4' : 'notebook-body'">
      <slot>
        <template v-if="cell.note">
          <NotebookNote :slug="cell.slug" />
          <Button
            text
            severity="secondary"
            class="doc-link"
            :aria-expanded="sourceOpen"
            @click="sourceOpen = !sourceOpen"
            >{{ sourceOpen ? 'Hide source' : 'Edit source' }}</Button
          >
        </template>
        <NotebookCode v-if="!cell.note || sourceOpen" :slug="cell.slug" gutter />
        <template v-if="!cell.note">
          <div v-if="activeOutput" class="doc-out" :class="{ 'opacity-55': state === 'unsynced' }">
            <Tabs
              v-if="outputs.length > 1"
              :value="activeOutput"
              @update:value="selectedOutput = String($event)"
            >
              <TabList class="mb-2">
                <Tab v-for="name in outputs" :key="name" :value="name">{{ capitalize(name) }}</Tab>
              </TabList>
            </Tabs>
            <div v-else class="text-xs text-muted-color mb-1">{{ capitalize(activeOutput) }}</div>
            <p v-if="state === 'unmaterialized'" class="text-sm text-muted-color">
              No result yet: run the cell to see it here
            </p>
            <NotebookOutput v-else :key="activeOutput" :slug="cell.slug" :name="activeOutput" />
          </div>
          <Button
            text
            severity="secondary"
            class="doc-link"
            :aria-expanded="logsOpen"
            @click="logsOpen = !logsOpen"
            >{{ logsOpen ? 'Hide logs' : 'Logs' }}</Button
          >
          <NotebookLogs v-if="logsOpen" :slug="cell.slug" />
        </template>
      </slot>
    </div>
    <UnsavedStateRow
      v-if="hasDraft && ($slots.default || (cell.note && !sourceOpen))"
      :slug="cell.slug"
      :run="!!$slots.default"
    />
    <NotebookCellFooter
      v-else-if="!hasDraft && ($slots.default || state !== 'synced')"
      :notebook="!$slots.default"
      :state="state"
      :causes="causes"
      :reused="reused"
      :cell="cell"
    />
  </div>
</template>

<script setup lang="ts">
import type { NotebookCellProps } from '@/components/notebooks/cell/cell.interface'
import { computed, ref } from 'vue'
import { Button, Tabs, TabList, Tab } from 'primevue'
import { Clock, LoaderCircle, Lock } from '@lucide/vue'
import { useFlowStore } from '@/store/flow'
import { agentToolVerb } from '@/components/notebooks/cell/cell.const'
import { capitalize } from '@/helpers/string'
import NotebookCellHeader from '@/components/notebooks/cell/NotebookCellHeader.vue'
import UnsavedStateRow from './UnsavedStateRow.vue'
import NotebookCellFooter from '@/components/notebooks/cell/NotebookCellFooter.vue'
import NotebookOutput from '@/components/notebooks/cell/NotebookOutput.vue'
import NotebookCode from '@/components/notebooks/cell/NotebookCode.vue'
import NotebookLogs from '@/components/notebooks/cell/NotebookLogs.vue'
import NotebookNote from '@/components/notebooks/cell/NotebookNote.vue'

const props = defineProps<NotebookCellProps>()

const flowStore = useFlowStore()

const sourceOpen = ref(false)
const logsOpen = ref(false)
const selectedOutput = ref<string>()
const hasDraft = computed(() => flowStore.drafts.has(props.cell.slug))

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

const outputs = computed(() => {
  const names = Object.keys(props.cell.kinds)
  const primary = props.cell.primary
  return primary && names.includes(primary)
    ? [primary, ...names.filter((name) => name !== primary)]
    : names
})
const activeOutput = computed(() =>
  selectedOutput.value && outputs.value.includes(selectedOutput.value)
    ? selectedOutput.value
    : outputs.value[0],
)
</script>

<style scoped>
@reference "@/assets/css/index.css";

.card {
  @apply bg-(--p-card-background) border border-surface rounded-lg overflow-hidden p-5 shadow-(--p-card-shadow) relative transition-colors flex flex-col;
}
.live-body {
  @apply min-h-0 flex-1 overflow-y-auto;
}
.notebook-body {
  @apply flex flex-col gap-2 min-w-0 overflow-visible pt-[8px];
}
.doc-link {
  @apply self-start text-xs text-muted-color hover:text-primary border-none p-0 bg-transparent!;
}
.doc-out {
  @apply pt-1 max-w-full overflow-x-auto;
}
.doc-out :deep(.p-tablist-tab-list) {
  @apply gap-4 bg-transparent border-0 border-b border-surface;
}
.doc-out :deep(.p-tablist) {
  background: transparent;
}
.doc-out :deep(.p-tab) {
  @apply p-0 pb-1.5 text-sm font-normal bg-transparent border-0 border-b-2 border-transparent;
}
.doc-out :deep(.p-tab-active) {
  border-color: var(--p-primary-color);
}
.doc-out :deep(.p-tablist-active-bar) {
  display: none;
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
