<template>
  <LuiDialog
    v-model:visible="visible"
    class="monitoring-dialog"
    flush
    dismissable-mask
    :aria-labelledby="titleId"
    @show="load"
  >
    <template #header>
      <TraceDialogHeader :title-id="titleId" :title="title" :event-id="eventId" :trace="trace" />
    </template>
    <div class="monitoring-dialog-content">
      <TraceLoader v-if="!trace && loading" />
      <div v-else-if="error" class="state">
        <MErrorState :error="error" @retry="load" />
      </div>
      <div v-else-if="emptyState" class="state">
        <MEmpty :title="emptyState.title" :detail="emptyState.detail" />
      </div>
      <div v-else-if="selectedSpan" class="content" :class="{ loading }" :aria-busy="loading">
        <TraceSpans
          :tree="tree"
          :count="spans.length"
          :range="range"
          :selected-span-id="selectedSpan.span_id"
          @select="selectSpan"
        />
        <TraceBody :span="selectedSpan" />
      </div>
    </div>
  </LuiDialog>
</template>

<script setup lang="ts">
import { computed, ref, shallowRef, useId, watch } from 'vue'
import { LuiDialog } from '@luml/lui'
import { api, ApiError } from '@/api'
import type { TraceDetailResponse, TraceSpan } from '@/api/monitoring/interfaces'
import { useFiltersStore } from '@/store/filters'
import { NOT_FOUND_STATUS } from '@/constants/traces'
import {
  buildSpanTree,
  getSpanRange,
  getTraceDetailEmptyState,
  TRACE_NOT_FOUND_STATE,
} from '@/utils/traces'
import MEmpty from '@/components/MEmpty.vue'
import MErrorState from '@/components/MErrorState.vue'
import TraceDialogHeader from '@/components/traces/TraceDialogHeader.vue'
import TraceLoader from '@/components/traces/TraceLoader.vue'
import TraceSpans from '@/components/traces/TraceSpans.vue'
import TraceBody from '@/components/traces/TraceBody.vue'

interface Props {
  eventId: string | null
}

const props = defineProps<Props>()

const visible = defineModel<boolean>('visible', { required: true })

const filtersStore = useFiltersStore()

const loaded = shallowRef<{ eventId: string; response: TraceDetailResponse | null } | null>(null)
const error = shallowRef<Error | null>(null)
const loading = ref(false)
const selection = shallowRef<{ eventId: string; spanId: string } | null>(null)

const titleId = useId()

let requestId = 0

const current = computed(() =>
  loaded.value && loaded.value.eventId === props.eventId ? loaded.value : null,
)

const response = computed(() => current.value?.response ?? null)

const trace = computed(() => response.value?.trace ?? null)

const spans = computed(() => trace.value?.spans ?? [])

const tree = computed(() => buildSpanTree(spans.value))

const range = computed(() => getSpanRange(spans.value))

const emptyState = computed(() => {
  if (!current.value) return null
  return response.value ? getTraceDetailEmptyState(response.value) : TRACE_NOT_FOUND_STATE
})

const selectedSpan = computed<TraceSpan | null>(() => {
  const current = selection.value
  const selected =
    current && current.eventId === props.eventId
      ? spans.value.find((span) => span.span_id === current.spanId)
      : undefined
  return selected ?? tree.value[0] ?? null
})

const title = computed(() => tree.value[0]?.name ?? 'Trace')

async function load() {
  const eventId = props.eventId
  if (!eventId) return
  const id = ++requestId
  loading.value = true
  try {
    const result = await api.monitoring.getTraceDetail(filtersStore.dimensions, eventId)
    if (id !== requestId) return
    loaded.value = { eventId, response: result }
    error.value = null
  } catch (e) {
    if (id !== requestId) return
    if (e instanceof ApiError && e.status === NOT_FOUND_STATUS) {
      loaded.value = { eventId, response: null }
      error.value = null
      return
    }
    error.value = e instanceof Error ? e : new Error(String(e))
  } finally {
    if (id === requestId) loading.value = false
  }
}

watch(
  () => filtersStore.dimensions,
  () => {
    if (visible.value) load()
  },
)

function selectSpan(span: TraceSpan) {
  if (!props.eventId) return
  selection.value = { eventId: props.eventId, spanId: span.span_id }
}
</script>

<style scoped>
.monitoring-dialog-content {
  height: 100%;
  overflow: hidden;
  border-top: 1px solid var(--p-content-border-color);
}

.content {
  display: flex;
  height: 100%;
  min-height: 0;
  transition: opacity 0.2s;
}

.content.loading {
  opacity: 0.5;
  pointer-events: none;
}

.state {
  padding: 20px;
}
</style>
