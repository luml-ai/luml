<template>
  <div class="content">
    <div class="model-info">
      <div v-if="outputs">
        <header class="header">
          <div class="name">
            <CircuitBoard :size="16" color="var(--p-primary-color)" />
            <span>{{ name }}</span>
          </div>
          <div class="header-right">
            <LuiButton v-if="spansExist" severity="secondary" variant="outlined" @click="showSpans">
              <ListTree :size="16" />
              Trace
            </LuiButton>
            <AnnotationsButton
              v-if="isAnnotationsButtonVisible"
              :count="annotationsStore.evalAnnotations.length"
              @click="showAnnotations"
            />
          </div>
        </header>
        <div class="items-list">
          <LuiValueView
            v-for="item in outputs"
            :key="item.title"
            :title="item.title"
            :text="item.text"
          />
        </div>
      </div>
      <div v-if="references" class="references">
        <header class="header">
          <div class="name">
            <FileText :size="16" color="var(--p-primary-color)" />
            <span>References</span>
          </div>
        </header>
        <div class="items-list">
          <LuiValueView
            v-for="item in references"
            :key="item.title"
            :title="item.title"
            :text="item.text"
          />
        </div>
      </div>
    </div>
    <div class="scores-block">
      <header class="header">
        <div class="name">
          <CircuitBoard :size="16" color="var(--p-primary-color)" />
          <span>Scores</span>
          <span style="color: var(--p-text-muted-color)">({{ scores.length }})</span>
        </div>
        <LuiButton
          severity="secondary"
          variant="text"
          :aria-label="scoresBlockHeight ? 'Collapse scores' : 'Expand scores'"
          @click="toggleScores"
        >
          <template #icon>
            <component :is="scoresBlockHeight ? Minimize2 : Maximize2" :size="16"></component>
          </template>
        </LuiButton>
      </header>
      <div
        class="scores-block-content"
        :style="{
          height: scoresBlockHeight + 'px',
        }"
      >
        <div ref="scoresRef" class="scores-wrapper">
          <EvalsScoresSingle :scores="scores"></EvalsScoresSingle>
        </div>
      </div>
    </div>
  </div>
  <AnnotationsView
    v-if="isAnnotationsVisible"
    :artifact-id="props.id"
    :dataset-id="evalsStore.selectedEval?.datasetId"
    :eval-id="evalsStore.selectedEval?.evalId"
    @close="closeAnnotations"
  />
</template>

<script lang="ts">
// Shared by the dialog's models: spans asked for later in any of them win.
let latestSpansRequest = 0
</script>

<script setup lang="ts">
import { CircuitBoard, FileText, Minimize2, Maximize2, ListTree } from '@lucide/vue'
import { LuiButton, LuiValueView, useToast } from '@luml/lui'
import { computed, onBeforeMount, onBeforeUnmount, onMounted, ref } from 'vue'
import { useEvalsStore } from '@/store/evals'
import { showReadErrorToast } from '@/lib/data/toasts'
import { useAnnotationsStore } from '@/store/annotations'
import { getErrorMessage, isEmpty } from '@/helpers/helpers'
import { isSnapshotWorkerTerminated } from '@/providers/snapshot-source/errors'
import EvalsScoresSingle from '../../scores/single/EvalsScoresSingle.vue'
import AnnotationsButton from '../../../annotations/AnnotationsButton.vue'
import AnnotationsView from '../../../annotations/view/AnnotationsView.vue'

type Props = {
  id: string
  name: string
}

const props = defineProps<Props>()

const evalsStore = useEvalsStore()

const toast = useToast()

const annotationsStore = useAnnotationsStore()

const scoresRef = ref<HTMLDivElement | null>()
const scoresBlockHeight = ref(0)
const spansExist = ref(false)
const isAnnotationsVisible = ref(false)

const modelData = computed(() =>
  evalsStore.currentEvalData?.find((item) => item.modelId === props.id),
)

const scores = computed(() => {
  if (!modelData.value) return []
  const result = Object.entries(modelData.value.scores).map(([name, value]) => ({
    name,
    value: +value,
  }))
  return result.filter((item) => !isNaN(item.value))
})

const outputs = computed(() => {
  const outputs = modelData.value?.outputs
  if (!outputs) return null
  return getFormattedItems(outputs)
})

const references = computed(() => {
  const references = modelData.value?.refs
  if (!references) return null
  return getFormattedItems(references)
})

const isAnnotationsButtonVisible = computed(() => {
  if (isAnnotationsVisible.value) return false
  if (annotationsStore.isEditAvailable) return true
  return annotationsStore.evalAnnotations.length > 0
})

function toggleScores() {
  const height = scoresRef.value?.clientHeight || 0
  if (scoresBlockHeight.value === 0) {
    scoresBlockHeight.value = height
  } else {
    scoresBlockHeight.value = 0
  }
}

function getFormattedItems(object: object) {
  return Object.entries(object).map((item) => ({ title: item[0], text: item[1] }))
}

async function showSpans() {
  const request = ++latestSpansRequest
  try {
    if (!evalsStore.selectedEval) throw new Error('No dataset or eval selected')
    const { datasetId, evalId } = evalsStore.selectedEval
    const trace = await evalsStore.getEvalSpansTree(props.id, datasetId, evalId)
    // The store outlives this dialog: a closed one must not open the trace dialog.
    if (closed || request !== latestSpansRequest) return
    evalsStore.setSelectedTrace(trace, props.id)
  } catch (error) {
    showReadErrorToast(toast, error, 'Failed to load spans')
  }
}

function showAnnotations() {
  isAnnotationsVisible.value = true
}

function closeAnnotations() {
  isAnnotationsVisible.value = false
}

let closed = false

onBeforeUnmount(() => {
  closed = true
})

onBeforeMount(async () => {
  try {
    if (
      isEmpty(props.id) ||
      isEmpty(evalsStore.selectedEval?.datasetId) ||
      isEmpty(evalsStore.selectedEval?.evalId)
    ) {
      throw new Error('Artifact ID, dataset ID and eval ID are required')
    }
    await annotationsStore.getEvalAnnotations(
      props.id,
      String(evalsStore.selectedEval?.datasetId),
      String(evalsStore.selectedEval?.evalId),
    )
  } catch (error) {
    showReadErrorToast(toast, error, getErrorMessage(error, 'Failed to get annotations'))
  }
})

onMounted(async () => {
  if (!evalsStore.selectedEval) {
    spansExist.value = false
  } else {
    const { datasetId, evalId } = evalsStore.selectedEval
    try {
      const traceId = await evalsStore.getTraceId(props.id, datasetId, evalId)
      spansExist.value = !!traceId
    } catch (error) {
      if (!isSnapshotWorkerTerminated(error)) throw error
    }
  }
})
</script>

<style scoped>
.content {
  display: flex;
  flex-direction: column;
  overflow: hidden;
  height: 100%;
  flex: 1 1 auto;
  min-width: 434px;
}
.content:not(:last-child) {
  border-right: 1px solid var(--p-divider-border-color);
}
.model-info {
  display: flex;
  flex-direction: column;
  gap: 20px;
  padding: 0 20px 20px;
  overflow-y: auto;
  flex: 1 1 auto;
}
.header {
  display: flex;
  align-items: center;
  justify-content: space-between;
  margin-bottom: 20px;
  min-height: 33px;
}
.header-right {
  display: flex;
  gap: 4px;
  align-items: center;
}
.name {
  display: flex;
  align-items: center;
  gap: 4px;
  font-size: 14px;
  font-weight: 500;
}
.scores-block {
  border-top: 1px solid var(--p-divider-border-color);
  flex: 0 0 auto;
  padding: 0 20px;
}
.items-list {
  display: flex;
  flex-direction: column;
  gap: 8px;
}
.scores-block-content {
  max-height: 400px;
  transition: height 0.3s ease-in-out;
  overflow-y: auto;
}
.scores-wrapper {
  padding-bottom: 20px;
}
</style>
