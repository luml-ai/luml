<template>
  <TraceDrawer
    v-model:visible="visible"
    title="Trace details"
    max-width="calc(100vw - 140px)"
    modal
  >
    <TraceSpans
      :tree="tree"
      :selected-span-id="selectedSpan.span_id"
      :count="count"
      :max-span-time="maxSpanTime"
      :min-span-time="minSpanTime"
      @select="setSelectedSpan"
    ></TraceSpans>
    <TraceBody
      ref="body"
      :data="selectedSpan"
      :artifact-id="artifactId"
      :trace-id="traceId"
    ></TraceBody>
  </TraceDrawer>
</template>

<script setup lang="ts">
import type { TraceSpan } from '@/interfaces/interfaces'
import { ref, useTemplateRef } from 'vue'
import TraceSpans from './TraceSpans.vue'
import TraceBody from './body/TraceBody.vue'
import TraceDrawer from '../TraceDrawer.vue'

type Props = {
  tree: TraceSpan[]
  count: number
  maxSpanTime: number | null
  minSpanTime: number | null
  artifactId: string
  traceId: string
}

const props = defineProps<Props>()

const visible = defineModel<boolean>('visible')

const selectedSpan = ref<TraceSpan>(props.tree[0] as TraceSpan)

const body = useTemplateRef('body')

// Selecting the same span again does not change the selection, so it retries a failed load.
function setSelectedSpan(span: TraceSpan) {
  if (span.span_id === selectedSpan.value.span_id) body.value?.retryFailedPayload()
  selectedSpan.value = span
}
</script>
