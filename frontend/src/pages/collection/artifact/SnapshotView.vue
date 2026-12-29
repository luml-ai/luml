<template>
  <div v-if="loading">
    <LuiSkeleton style="height: 210px; margin-bottom: 20px"></LuiSkeleton>
    <div
      style="display: grid; grid-template-columns: repeat(2, 1fr); gap: 20px; margin-bottom: 20px"
    >
      <LuiSkeleton style="height: 300px; width: 100%"></LuiSkeleton>
      <LuiSkeleton style="height: 300px; width: 100%"></LuiSkeleton>
    </div>
    <LuiSkeleton style="height: 210px; margin-bottom: 20px"></LuiSkeleton>
  </div>
  <ModelWeights
    v-if="summary"
    :summary="summary"
    :graph="summary.graph"
    style="margin-bottom: 20px"
  />
  <p v-if="summaryError" role="alert">Could not read the weights summary.</p>
  <ExperimentSnapshot
    v-if="
      hasSnapshot && artifactsStore.experimentSnapshotProvider && artifactsStore.currentArtifact
    "
    :provider="artifactsStore.experimentSnapshotProvider"
    :models-ids="[String(artifactsStore.currentArtifact.id)]"
    :models-info="artifactsInfo"
    :theme="themeStore.getCurrentTheme"
    :panel-source="source"
  >
    <template #rerun="{ rerun }">
      <RerunParent :id="rerun.id" :name="rerun.name" />
    </template>
  </ExperimentSnapshot>
</template>

<script setup lang="ts">
import RerunParent from './RerunParent.vue'
import type { ModelInfo, ModelGraphData } from '@luml/experiments'
import { ExperimentSnapshot, ModelWeights, type WeightsSummary } from '@luml/experiments'
import { ModelDownloader } from '@/lib/bucket-service'
import { ArtifactTypeEnum } from '@/lib/api/artifacts/interfaces'
import { FnnxService } from '@/lib/fnnx/FnnxService'
import { computed, onBeforeMount, onUnmounted, ref, shallowRef } from 'vue'
import { useArtifactsStore } from '@/stores/artifacts'
import { LuiSkeleton } from '@luml/lui'
import { useExperimentSnapshotsDatabaseProvider } from '@/hooks/useExperimentSnapshotsDatabaseProvider'
import { getArtifactColorByIndex } from '@/helpers/helpers'
import { useThemeStore } from '@/stores/theme'

const artifactsStore = useArtifactsStore()
const { init } = useExperimentSnapshotsDatabaseProvider()
const themeStore = useThemeStore()

const summary = shallowRef<WeightsSummary & { graph?: ModelGraphData }>()
const summaryError = ref(false)
const controller = new AbortController()
onUnmounted(() => controller.abort())
const hasSnapshot = computed(() => {
  const artifact = artifactsStore.currentArtifact
  return artifact && !!FnnxService.findExperimentSnapshotArchiveName(artifact.file_index)
})
const loading = ref(true)

const source = computed(() => {
  const artifact = artifactsStore.currentArtifact
  return artifact
    ? { kind: 'artifact' as const, id: String(artifact.id), name: artifact.name }
    : undefined
})

const artifactsInfo = computed(() => {
  const data: Record<string, ModelInfo> = {}
  if (artifactsStore.currentArtifact) {
    data[artifactsStore.currentArtifact.id] = {
      name: artifactsStore.currentArtifact.name,
      color: getArtifactColorByIndex(0),
    }
  }
  return data
})

onBeforeMount(async () => {
  const artifact = artifactsStore.currentArtifact
  if (!artifact) return
  const snapshot =
    hasSnapshot.value && !artifactsStore.experimentSnapshotProvider
      ? init([artifact]).catch(console.error)
      : undefined
  if (artifact.type === ArtifactTypeEnum.model && artifact.has_weights_summary) {
    try {
      summary.value = await FnnxService.readWeightsSummary(
        new ModelDownloader(artifactsStore.downloadUrlSource(artifact.id)),
        artifact.file_index,
        artifact.size,
        controller.signal,
      )
    } catch {
      summaryError.value = true
    }
  }
  await snapshot
  loading.value = false
})
</script>

<style scoped></style>
