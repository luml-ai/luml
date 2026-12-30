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
    <div class="py-4 live-body nowheel" :class="{ 'notebook-body': !$slots.default }">
      <slot>
        <Accordion v-model:value="activePanels" multiple>
          <AccordionPanel v-if="cell.note" value="note" :pt="ACCORDION_PANEL_PT">
            <AccordionHeader :pt="ACCORDION_HEADER_PT">Note</AccordionHeader>
            <AccordionContent :pt="ACCORDION_CONTENT_PT">
              <NotebookNote v-if="activePanels.includes('note')" :slug="cell.slug" />
            </AccordionContent>
          </AccordionPanel>
          <AccordionPanel value="code" :pt="ACCORDION_PANEL_PT">
            <AccordionHeader :pt="ACCORDION_HEADER_PT">Code</AccordionHeader>
            <AccordionContent :pt="ACCORDION_CONTENT_PT">
              <NotebookCode
                v-if="activePanels.includes('code')"
                :slug="cell.slug"
                gutter
                class="ml-5"
              />
            </AccordionContent>
          </AccordionPanel>
          <AccordionPanel value="logs" :pt="ACCORDION_PANEL_PT">
            <AccordionHeader :pt="ACCORDION_HEADER_PT">Logs</AccordionHeader>
            <AccordionContent :pt="ACCORDION_CONTENT_PT">
              <NotebookLogs v-if="activePanels.includes('logs')" :slug="cell.slug" />
            </AccordionContent>
          </AccordionPanel>
          <AccordionPanel
            v-for="output in outputs"
            :key="output.name"
            :value="output.name"
            :pt="ACCORDION_PANEL_PT"
          >
            <AccordionHeader :pt="ACCORDION_HEADER_PT">{{ output.label }}</AccordionHeader>
            <AccordionContent :pt="ACCORDION_CONTENT_PT">
              <NotebookOutput
                v-if="activePanels.includes(output.name)"
                :slug="cell.slug"
                :name="output.name"
              />
            </AccordionContent>
          </AccordionPanel>
        </Accordion>
      </slot>
    </div>
    <UnsavedStateRow
      v-if="flowStore.drafts.has(cell.slug) && ($slots.default || !activePanels.includes('code'))"
      :slug="cell.slug"
      :run="!!$slots.default"
    />
    <NotebookCellFooter
      v-else-if="!flowStore.drafts.has(cell.slug)"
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
import { Accordion, AccordionContent, AccordionHeader, AccordionPanel } from 'primevue'
import { Clock, LoaderCircle, Lock } from '@lucide/vue'
import { useFlowStore } from '@/store/flow'
import { agentToolVerb } from '@/components/notebooks/cell/cell.const'
import {
  ACCORDION_CONTENT_PT,
  ACCORDION_HEADER_PT,
  ACCORDION_PANEL_PT,
} from '@/prime-vue/pass-through/accordion.pt'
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

const outputs = computed(() =>
  Object.keys(props.cell.kinds).map((name) => ({ name, label: capitalize(name) })),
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
.card:has(.notebook-body),
.notebook-body,
.notebook-body :deep(.p-accordioncontent-wrapper) {
  overflow: clip;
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
