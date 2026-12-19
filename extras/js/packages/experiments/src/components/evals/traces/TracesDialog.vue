<template>
  <TraceDrawer v-model:visible="visible" title="Evaluation details" max-width="calc(100vw - 32px)">
    <div v-if="showLoader" class="inputs-loader">
      <LuiSkeleton height="calc(100% - 20px)" />
    </div>
    <TracesInputs v-else :models-info="modelsInfo"></TracesInputs>
    <div class="main-content">
      <EvalsTabs
        v-if="evalsStore.evalsIdsList.length > 1"
        :ids="evalsStore.evalsIdsList"
        :current-id="evalsStore.currentEvalId"
        @update:current-id="onCurrentEvalIdUpdate"
      ></EvalsTabs>
      <div v-if="showLoader" class="models-loader">
        <LuiSkeleton height="calc(100% - 20px)" />
      </div>
      <TracesModels v-else :models-info="modelsInfo" class="models"></TracesModels>
    </div>
  </TraceDrawer>
</template>

<script setup lang="ts">
import type { ModelsInfo } from '@/interfaces/interfaces'
import { LuiSkeleton, useToast } from '@luml/lui'
import TracesInputs from './inputs/TracesInputs.vue'
import TracesModels from './models/TracesModels.vue'
import EvalsTabs from './EvalsTabs.vue'
import { useEvalsStore } from '@/store/evals'
import { showReadErrorToast } from '@/lib/data/toasts'
import { getErrorMessage } from '@/helpers/helpers'
import { useMinLoading } from '@/hooks/useMinLoading'
import { computed } from 'vue'
import TraceDrawer from './TraceDrawer.vue'

type Props = {
  modelsInfo: ModelsInfo
}

defineProps<Props>()

const toast = useToast()

const visible = defineModel<boolean>('visible')

const evalsStore = useEvalsStore()
const showLoader = useMinLoading(computed(() => evalsStore.currentEvalDataLoading))

let latestEvalRequest = 0

async function onCurrentEvalIdUpdate(evalId: string) {
  const request = ++latestEvalRequest
  // A tab clicked later, or a dialog closed or opened for another eval meanwhile, wins.
  const shown = evalsStore.currentEvalData
  try {
    evalsStore.setCurrentEvalDataLoading(true)
    const artifactId = shown?.[0]?.modelId
    if (!artifactId) return
    const evalData = await evalsStore.getProvider.getEvalById(artifactId, evalId)
    if (request !== latestEvalRequest || evalsStore.currentEvalData !== shown) return
    evalsStore.setCurrentEvalData([evalData])
  } catch (error) {
    showReadErrorToast(toast, error, getErrorMessage(error))
  } finally {
    if (request === latestEvalRequest) evalsStore.setCurrentEvalDataLoading(false)
  }
}
</script>

<style scoped>
.main-content {
  flex: 1 1 auto;
  display: flex;
  flex-direction: column;
  gap: 16px;
  overflow: hidden;
}

.models {
  overflow-x: auto;
  flex: 1 1 auto;
}

.inputs-loader {
  width: 380px;
  border-right: 1px solid var(--p-divider-border-color);
  flex: 0 0 auto;
  overflow: hidden;
  padding: 0 20px;
}

.models-loader {
  padding: 0 20px;
  flex: 1 1 auto;
}
</style>
