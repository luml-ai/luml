<template>
  <div class="body">
    <div class="content">
      <header class="header">
        <div class="header-left">
          <h4 class="title">
            <component :is="spanTypeData.icon" :size="16" :color="spanTypeData.color" />
            <span>{{ data.name }}</span>
          </h4>
          <div class="info">
            <History :size="12" />
            <span>{{ time }}</span>
          </div>
        </div>
        <div class="header-right">
          <AnnotationsButton
            v-if="showAnnotationsButton"
            :count="annotationsStore.spanAnnotations.length"
            @click="showAnnotations"
          />
        </div>
      </header>
      <LuiTabs :items="tabs" aria-label="Span details" class="tabs">
        <template #default="{ item }">
          <div class="tab-content">
            <div v-if="payloadMessage">{{ payloadMessage }}</div>
            <div v-else-if="item.entries" class="items">
              <LuiValueView
                v-for="[key, value] in item.entries"
                :key="key"
                :title="key"
                :text="value"
              />
            </div>
            <div v-else>{{ item.label }} not found.</div>
          </div>
        </template>
      </LuiTabs>
    </div>
    <AnnotationsView
      v-if="isAnnotationsVisible"
      :artifact-id="artifactId"
      :trace-id="traceId"
      :span-id="data.span_id"
      class="annotations-view"
      @close="closeAnnotations"
    />
  </div>
</template>

<script setup lang="ts">
import type { SpanPayload, TraceSpan } from '@/interfaces/interfaces'
import { computed, ref, shallowRef, watch } from 'vue'
import { History } from '@lucide/vue'
import { LuiTabs, LuiValueView, useToast } from '@luml/lui'
import { getErrorMessage, getFormattedTime, getSpanTypeData, safeParse } from '@/helpers/helpers'
import { useAnnotationsStore } from '@/store/annotations'
import { useEvalsStore } from '@/store/evals'
import { showReadErrorToast } from '@/lib/data/toasts'
import AnnotationsButton from '../../../../annotations/AnnotationsButton.vue'
import AnnotationsView from '../../../../annotations/view/AnnotationsView.vue'

type Props = {
  data: TraceSpan
  artifactId: string
  traceId: string
}

const props = defineProps<Props>()

const annotationsStore = useAnnotationsStore()
const evalsStore = useEvalsStore()
const toast = useToast()

const isAnnotationsVisible = ref(false)
const annotationsLoading = ref(false)
const payload = shallowRef<SpanPayload | null>(null)
const payloadStatus = ref<'ready' | 'loading' | 'error'>('ready')
let payloadRequestId = 0

const span = computed<TraceSpan>(() => {
  return payload.value ? { ...props.data, ...payload.value } : props.data
})

const payloadMessage = computed(() => {
  if (payloadStatus.value === 'loading') return 'Loading span data.'
  if (payloadStatus.value === 'error') return 'Cannot load span data.'
  return null
})

const spanTypeData = computed(() => {
  return getSpanTypeData(props.data.dfs_span_type)
})

const time = computed(() => {
  return getFormattedTime(props.data.start_time_unix_nano, props.data.end_time_unix_nano)
})

const sortedAttributes = computed(() => {
  if (!span.value.attributes) return null
  const parsed =
    typeof span.value.attributes === 'string'
      ? safeParse(span.value.attributes)
      : span.value.attributes
  if (!parsed || typeof parsed !== 'object') return null
  return Object.entries(parsed).sort((a, b) => {
    return a[0].localeCompare(b[0], undefined, { numeric: true, sensitivity: 'base' })
  })
})

const sortedEvents = computed(() => {
  if (!span.value.events) return null
  const parsed =
    typeof span.value.events === 'string' ? safeParse(span.value.events) : span.value.events
  if (!parsed || typeof parsed !== 'object') return null
  return Object.entries(parsed).sort((a, b) => {
    return a[0].localeCompare(b[0], undefined, { numeric: true, sensitivity: 'base' })
  })
})

const tabs = computed(() => [
  { label: 'Attributes', value: 'attributes', entries: sortedAttributes.value },
  { label: 'Events', value: 'events', entries: sortedEvents.value },
  { label: 'Metadata', value: 'metadata', entries: span.value.attributes ? [] : null },
])

const showAnnotationsButton = computed(() => {
  if (isAnnotationsVisible.value) return false
  if (annotationsStore.isEditAvailable) return true
  return annotationsStore.spanAnnotations.length > 0
})

function showAnnotations() {
  isAnnotationsVisible.value = true
}

function closeAnnotations() {
  isAnnotationsVisible.value = false
}

async function getAnnotations() {
  try {
    annotationsLoading.value = true
    await annotationsStore.getSpanAnnotations(props.artifactId, props.traceId, props.data.span_id)
  } catch (error) {
    showReadErrorToast(toast, error, getErrorMessage(error, 'Failed to get annotations'))
  } finally {
    annotationsLoading.value = false
  }
}

// Only an explicit `payloadLoaded: false` fetches, so spans from providers that predate
// the flag keep showing what they carry. `keepShown`: a re-read after a refresh shows the
// current payload until the new one arrives.
async function loadPayload(selected: TraceSpan, keepShown = false) {
  const requestId = ++payloadRequestId
  const { artifactId, traceId } = props
  if (selected.payloadLoaded !== false) {
    payload.value = null
    payloadStatus.value = 'ready'
    return
  }
  const cached = evalsStore.getCachedSpanPayload(artifactId, traceId, selected.span_id)
  if (cached) {
    payload.value = cached
    payloadStatus.value = 'ready'
    return
  }
  if (!keepShown || !payload.value) {
    payload.value = null
    payloadStatus.value = 'loading'
  }
  try {
    const result = await evalsStore.loadSpanPayload(artifactId, traceId, selected.span_id)
    if (requestId !== payloadRequestId) return
    payload.value = result
    payloadStatus.value = 'ready'
  } catch {
    if (requestId !== payloadRequestId) return
    payloadStatus.value = 'error'
  }
}

function retryFailedPayload() {
  if (payloadStatus.value === 'error') loadPayload(props.data)
}

defineExpose({ retryFailedPayload })

watch(
  () => [props.artifactId, props.traceId, props.data.span_id, props.data.payloadLoaded],
  () => loadPayload(props.data),
  { immediate: true },
)

watch(
  () => evalsStore.spanPayloadsVersion,
  () => loadPayload(props.data, true),
)

watch(
  () => props.data.span_id,
  async (spanId) => {
    if (!spanId) return
    await getAnnotations()
  },
  {
    immediate: true,
  },
)
</script>

<style scoped>
.body {
  flex: 1 1 auto;
  overflow-x: auto;
  display: flex;
}

.content {
  display: flex;
  flex-direction: column;
  flex: 1 1 auto;
  overflow: hidden;
  min-width: 434px;
}

.content:not(:last-child) {
  border-right: 1px solid var(--p-divider-border-color);
}

.header {
  padding: 8px 20px;
  margin-bottom: 8px;
  display: flex;
  justify-content: space-between;
  align-items: center;
}

.title {
  display: flex;
  align-items: center;
  gap: 4px;
  font-size: 14px;
  font-weight: 500;
  margin-bottom: 4px;
  white-space: nowrap;
  overflow: hidden;
  text-overflow: ellipsis;
}

.info {
  padding-left: 8px;
  display: flex;
  gap: 4px;
  align-items: center;
  color: var(--p-text-muted-color);
  font-size: 12px;
  margin-bottom: 8px;
}

.tabs {
  --p-tabs-tablist-background: transparent;
  --p-tabs-tabpanel-background: transparent;
  flex: 1 1 auto;
  display: grid;
  grid-template-rows: auto minmax(0, 1fr);
  overflow: hidden;
}

.tab-content {
  box-sizing: border-box;
  height: 100%;
  padding: 8px 20px;
  overflow-y: auto;
}

.items {
  display: flex;
  flex-direction: column;
  gap: 8px;
}

.annotations-view {
  max-width: 380px;
}
</style>
