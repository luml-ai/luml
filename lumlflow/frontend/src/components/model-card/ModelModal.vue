<template>
  <LuiDialog
    :visible="modelCardStore.dialogVisible"
    dismissable-mask
    class="w-[calc(100vw-32px)]! rounded-lg!"
    :style="{ height: 'calc(100vh - 115px)', maxWidth: hasGraph ? '1200px' : '938px' }"
    @update:visible="onVisibleChange"
  >
    <template #header
      ><span class="uppercase">{{ dialogHeader }}</span></template
    >
    <div class="flex flex-col gap-4 h-full">
      <LuiSkeleton v-if="modelCardStore.modelCardLoading" class="flex-1" />
      <template v-else>
        <div v-if="hasGraph || viewerRoute" class="flex items-center gap-4">
          <LuiTabs
            v-if="hasGraph"
            aria-label="Model view"
            :items="tabs"
            :model-value="modelCardStore.activeTab"
            @update:model-value="modelCardStore.selectTab($event as ModelTab)"
          />
          <RouterLink v-if="viewerRoute" v-slot="{ href, navigate }" custom :to="viewerRoute">
            <LuiButton
              :href="href"
              label="Open this model in file viewer"
              severity="secondary"
              size="small"
              class="ml-auto shrink-0"
              @click="
                (event: MouseEvent) => {
                  navigate(event)
                  closeUnlessNewTab(event)
                }
              "
            >
              <template #icon><FolderOpen :size="14" /></template>
            </LuiButton>
          </RouterLink>
        </div>
        <template v-if="modelCardStore.activeTab === 'graph'">
          <ModelWeights
            v-if="modelCardStore.modelGraph"
            :summary="modelCardStore.modelGraph.weights_summary ?? { layers: [] }"
            :graph="modelCardStore.modelGraph.model_graph"
            initial-view="Graph"
            :collapsible="false"
          />
          <div
            v-else-if="modelCardStore.modelGraphError"
            role="alert"
            class="flex-1 flex flex-col items-center justify-center gap-3 text-muted-color"
          >
            <span>Failed to load the model graph: {{ modelCardStore.modelGraphError }}</span>
            <LuiButton
              label="Retry"
              severity="secondary"
              size="small"
              @click="modelCardStore.loadModelGraph()"
            />
          </div>
          <LuiSkeleton v-else class="flex-1" />
        </template>
        <div
          v-else-if="!modelCardStore.modelCardHtmlUrl"
          class="flex-1 flex items-center justify-center text-muted-color"
        >
          No model card available
        </div>
        <div v-else class="iframe-wrapper">
          <iframe
            :src="modelCardStore.modelCardHtmlUrl"
            :style="{ zoom: zoom / 100 }"
            sandbox="allow-scripts"
            class="model-card-iframe"
            title="Model card"
          />
          <UiZoom
            :model-value="zoom.toString()"
            class="zoom-button"
            @zoom-out="zoomOut"
            @zoom-in="zoomIn"
            @update:model-value="(value) => zoomChange(Number(value))"
          />
        </div>
      </template>
    </div>
  </LuiDialog>
</template>

<script setup lang="ts">
import { computed, ref } from 'vue'
import { LuiButton, LuiDialog, LuiSkeleton, LuiTabs } from '@luml/lui'
import { FolderOpen } from '@lucide/vue'
import { ModelWeights } from '@luml/experiments'
import { useModelCardStore, type ModelTab } from '@/store/model-card'
import { streamToken } from '@/api/streams/flow'
import { parentDirectory } from '@/helpers/path'
import { ROUTE_NAMES } from '@/router/router.const'
import UiZoom from '@/components/ui/UiZoom.vue'

const modelCardStore = useModelCardStore()

const zoom = ref(100)

const dialogHeader = computed(() => modelCardStore.modelData?.name ?? 'Model Card')
const tabs = computed(() => [
  ...(modelCardStore.modelCardHtmlUrl ? [{ label: 'Model card', value: 'card' }] : []),
  { label: 'Graph', value: 'graph' },
])
const hasGraph = computed(() => !!modelCardStore.modelData?.has_graph)
// The file viewer needs the workspace key as well as a file it can show.
const viewerRoute = computed(() => {
  const file = modelCardStore.modelData?.file_path
  if (!file || !streamToken()) return undefined
  return { name: ROUTE_NAMES.WORKSPACES, query: { directory: parentDirectory(file), file } }
})

function zoomOut() {
  zoom.value = Math.max(zoom.value - 25, 20)
}

function zoomIn() {
  zoom.value = Math.min(zoom.value + 25, 400)
}

function zoomChange(value: number) {
  if (!Number.isFinite(value)) {
    return
  }
  zoom.value = Math.min(Math.max(value, 20), 400)
}

function closeUnlessNewTab(event: MouseEvent) {
  if (event.metaKey || event.ctrlKey || event.shiftKey) return
  onVisibleChange(false)
}

function onVisibleChange(visible: boolean) {
  if (!visible) {
    modelCardStore.hideModelCard()
    zoom.value = 100
  }
}
</script>

<style scoped>
.iframe-wrapper {
  width: 100%;
  flex: 1;
  min-height: 0;
  border: 1px solid var(--p-content-border-color);
  background-color: var(--p-card-background);
  border-radius: 8px;
  box-shadow: var(--p-card-shadow);
  overflow: auto;
  position: relative;
}
.model-card-iframe {
  width: 100%;
  min-height: 100%;
  border: none;
  outline: none;
  display: block;
}
.zoom-button {
  position: absolute;
  top: 10px;
  right: 10px;
}
</style>
