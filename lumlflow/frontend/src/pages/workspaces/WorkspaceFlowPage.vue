<template>
  <div class="workspace-flow-page flex flex-col flex-1 min-h-0">
    <NotebookHeader />
    <div
      class="relative grid flex-1 min-h-0 grid-rows-[minmax(0,1fr)]"
      :class="{
        'grid-cols-[292px_1fr]': flowStore.isSidebarOpened,
        'grid-cols-[54px_1fr]': !flowStore.isSidebarOpened,
      }"
    >
      <NotebookCanvasView v-if="canvas" />
      <NotebooksSidebar :class="{ 'relative self-start': canvas }" />
      <div
        class="flex flex-col min-w-0 pt-[8px] pl-[8px] pr-[16px]"
        :class="{ 'relative pointer-events-none': canvas }"
      >
        <NotebookToolbar :notebook="flowStore.viewMode === 'notebook'" class="mb-[8px]" />
        <NotebookOpenFailure
          v-if="flowStore.openFailure"
          :failure="flowStore.openFailure"
          :busy="flowStore.isRepairing"
          @repair="flowStore.repairFlow"
          @retry="flowStore.retryOpen"
        />
        <NotebookBaseView v-else-if="flowStore.viewMode === 'notebook'" />
      </div>
    </div>
    <ExpandedCell
      v-if="expandedCell"
      :key="expandedCell.slug"
      :cell="expandedCell"
      v-model:visible="isExpandedCellVisible"
    />
    <CreateLaneDialog
      :visible="flowStore.isLaneForkPromptVisible"
      :from="flowStore.forkFrom"
      @created="flowStore.onLaneCreated"
      fork-required
      @update:visible="flowStore.setLaneForkPromptVisible"
    />
    <UploadModal
      v-model:visible="isUploadModalVisible"
      :experiment-id="flowStore.uploadExperimentTarget?.experimentId"
      :publish-experiment="flowStore.publishExperiment"
      :model-count="flowStore.uploadExperimentTarget?.models.length ?? 0"
      :model-output-sizes="modelOutputSizes"
      :default-name="experimentUploadName"
    />
    <UploadModal
      v-model:visible="isModelUploadModalVisible"
      :publish="flowStore.publishModel"
      :default-name="modelUploadName"
    />
  </div>
</template>

<script setup lang="ts">
import { computed, onUnmounted, watch } from 'vue'
import { useRoute } from 'vue-router'
import { useFlowStore } from '@/store/flow'
import { useDisableBrowserZoom } from '@/composables/useDisableBrowserZoom'
import { useUnsavedChangesGuard } from '@/composables/useDiscardConfirm'
import NotebookHeader from '@/components/notebooks/NotebookHeader.vue'
import NotebooksSidebar from '@/components/notebooks/NotebooksSidebar.vue'
import NotebookToolbar from '@/components/notebooks/NotebookToolbar.vue'
import NotebookBaseView from '@/components/notebooks/NotebookBaseView.vue'
import NotebookCanvasView from '@/components/notebooks/NotebookCanvasView.vue'
import NotebookOpenFailure from '@/components/notebooks/NotebookOpenFailure.vue'
import ExpandedCell from '@/components/notebooks/cell/ExpandedCell.vue'
import UploadModal from '@/components/upload/UploadModal.vue'
import CreateLaneDialog from '@/components/notebooks/lanes/CreateLaneDialog.vue'

const route = useRoute()
const flowStore = useFlowStore()
const canvas = computed(() => flowStore.viewMode === 'canvas' && !flowStore.openFailure)
useDisableBrowserZoom()
useUnsavedChangesGuard()

const directory = computed(() =>
  typeof route.query.directory === 'string' ? route.query.directory : null,
)

watch(directory, (flow) => flowStore.setFlow(flow), { immediate: true })

onUnmounted(() => flowStore.reset())

const expandedCell = computed(
  () => flowStore.cells.find((cell) => cell.slug === flowStore.expandedCellId) ?? null,
)

const isExpandedCellVisible = computed({
  get: () => expandedCell.value !== null,
  set: (visible: boolean) => {
    if (!visible) flowStore.setExpandedCellId(null)
  },
})

const isUploadModalVisible = computed({
  get: () => flowStore.uploadExperimentTarget !== null,
  set: (visible: boolean) => {
    if (!visible) flowStore.setUploadExperimentTarget(null)
  },
})

async function modelOutputSizes() {
  const target = flowStore.uploadExperimentTarget
  if (!target) return []
  const outputs = await Promise.all(
    target.models.map((name) => flowStore.fetchAssetPreview(target.slug, name)),
  )
  return outputs.flatMap((output) => (output.size === null ? [] : [output.size]))
}

const experimentUploadName = computed(() => {
  const target = flowStore.uploadExperimentTarget
  return target ? `${target.slug}.${target.output}` : ''
})

const isModelUploadModalVisible = computed({
  get: () => flowStore.uploadModelTarget !== null,
  set: (visible: boolean) => {
    if (!visible) flowStore.setUploadModelTarget(null)
  },
})

const modelUploadName = computed(() => {
  const target = flowStore.uploadModelTarget
  return target ? `${target.slug}.${target.output}` : ''
})
</script>

<style scoped></style>
