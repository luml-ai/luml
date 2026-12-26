<template>
  <RouterLink
    v-if="parent?.artifact_id && parent.data"
    class="text-primary"
    :to="{
      name: 'experiment-snapshot',
      params: {
        organizationId: route.params.organizationId,
        id: route.params.id,
        collectionId: parent.data.collection_id,
        artifactId: parent.artifact_id,
      },
    }"
    >{{ name }}</RouterLink
  >
  <span v-else>{{ name }}{{ parent?.is_deleted ? ' (deleted)' : '' }}</span>
</template>

<script setup lang="ts">
import { shallowRef, watch } from 'vue'
import { useRoute } from 'vue-router'
import { api } from '@/lib/api'
import type { LineageNode } from '@/lib/api/lineage/interfaces'

const props = defineProps<{ id: string; name: string }>()
const route = useRoute()
const parent = shallowRef<LineageNode>()

watch(
  () => [route.params.organizationId, route.params.id, route.params.artifactId, props.id] as const,
  async ([organization, orbit, artifact, id], _, onCleanup) => {
    parent.value = undefined
    let current = true
    onCleanup(() => {
      current = false
    })
    try {
      const graph = await api.lineage.getGraph(
        String(organization),
        String(orbit),
        String(artifact),
        1,
      )
      if (!current) return
      const focal = graph.nodes.find((node) => node.artifact_id === artifact)
      const inputs = new Set(
        graph.edges.filter((edge) => edge.target === focal?.id).map((edge) => edge.source),
      )
      const matches = graph.nodes.filter((node) => inputs.has(node.id) && node.experiment_id === id)
      const live = matches.find((node) => !node.is_deleted)
      parent.value = live ?? matches[0]
      if (!live && graph.truncated) {
        const input = await api.lineage.getExperimentInput(
          String(organization),
          String(orbit),
          String(artifact),
          id,
        )
        if (current) parent.value = input ?? undefined
      }
    } catch (error) {
      console.error('Failed to load experiment lineage', error)
    }
  },
  { immediate: true },
)
</script>
