<template>
  <div>
    <ComparisonHeader></ComparisonHeader>
    <ComparisonModelsList :models-info="artifactsInfo"></ComparisonModelsList>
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
    <ExperimentSnapshot
      v-else-if="artifactsStore.experimentSnapshotProvider"
      :provider="artifactsStore.experimentSnapshotProvider"
      :models-ids="artifactIdsList"
      :models-info="artifactsInfo"
      :theme="themeStore.getCurrentTheme"
      :panel-source="source"
    ></ExperimentSnapshot>
  </div>
</template>

<script setup lang="ts">
import type { ModelsInfo } from '@luml/experiments'
import type { Artifact } from '@/lib/api/artifacts/interfaces'
import { ComparisonHeader, ComparisonModelsList, ExperimentSnapshot } from '@luml/experiments'
import { computed, onUnmounted, ref, watch } from 'vue'
import { useRoute } from 'vue-router'
import { useArtifactsStore } from '@/stores/artifacts'
import { useExperimentSnapshotsDatabaseProvider } from '@/hooks/useExperimentSnapshotsDatabaseProvider'
import { LuiSkeleton } from '@luml/lui'
import { getArtifactColorByIndex } from '@/helpers/helpers'
import { useThemeStore } from '@/stores/theme'

const route = useRoute()
const themeStore = useThemeStore()
const artifactsStore = useArtifactsStore()
const { init, cancel } = useExperimentSnapshotsDatabaseProvider()

const loading = ref(false)

const artifactIdsList = computed(() => {
  if (!route.query.artifacts) return []
  if (Array.isArray(route.query.artifacts)) {
    return route.query.artifacts.filter((artifact) => artifact !== null).map(String)
  }
  return [String(route.query.artifacts)]
})

const artifactsList = ref<Artifact[]>([])

const source = computed(() => {
  const first = artifactsList.value[0]
  if (!first) return undefined
  return {
    kind: 'collection' as const,
    id: first.collection?.id ?? first.collection_id,
    name: first.collection?.name ?? first.collection_name,
  }
})

const artifactsInfo = computed(() => {
  return artifactsList.value.reduce((acc: ModelsInfo, artifact, index) => {
    const name = artifact.name
    const color = getArtifactColorByIndex(index)
    acc[artifact.id] = { name, color }
    return acc
  }, {})
})

// The set can change again before the previous one is open; only the latest one is shown.
let setChanges = 0

async function onArtifactIdsChange(newArtifactIds: string[]) {
  const change = ++setChanges
  // The older open must not set its provider while the new set's artifacts are fetched.
  cancel()
  try {
    loading.value = true
    artifactsStore.resetExperimentSnapshotProvider()
    artifactsList.value = []
    const promises = await Promise.allSettled(
      newArtifactIds.map((artifactId) => artifactsStore.getArtifact(artifactId)),
    )
    if (change !== setChanges) return
    const artifacts = promises
      .map((promise) => (promise.status === 'fulfilled' ? promise.value : null))
      .filter((artifact) => !!artifact)
    artifactsList.value = artifacts
    await init(artifactsList.value)
  } catch (e) {
    console.error(e)
  } finally {
    if (change === setChanges) loading.value = false
  }
}

onUnmounted(() => {
  artifactsStore.resetExperimentSnapshotProvider()
})

watch(artifactIdsList, onArtifactIdsChange, { immediate: true, deep: true })
</script>

<style scoped>
.loading-block {
  min-height: 300px;
  display: flex;
  justify-content: center;
  align-items: center;
}
</style>
