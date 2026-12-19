<template>
  <LuiBreadcrumb :items="breadcrumbs" style="padding-left: 0">
    <template #item="{ item }">
      <RouterLink :to="item.route">{{ item.label }}</RouterLink>
    </template>
  </LuiBreadcrumb>
</template>

<script setup lang="ts">
import { LuiBreadcrumb } from '@luml/lui'
import { computed } from 'vue'
import { useRoute } from 'vue-router'
import { useCollectionsStore } from '@/stores/collections'
import { useArtifactsStore } from '@/stores/artifacts'

const route = useRoute()
const collectionStore = useCollectionsStore()
const artifactsStore = useArtifactsStore()

const breadcrumbs = computed(() => {
  const list = [
    {
      label: 'Registry',
      route: `/organization/${route.params.organizationId}/orbit/${route.params.id}`,
    },
    {
      label: 'Collections',
      route: `/organization/${route.params.organizationId}/orbit/${route.params.id}`,
    },
  ]
  if (collectionStore.currentCollection) {
    list.push({
      label: collectionStore.currentCollection.name,
      route: `/organization/${route.params.organizationId}/orbit/${route.params.id}/collection/${route.params.collectionId}`,
    })
  }
  if (artifactsStore.currentArtifact) {
    list.push({
      label: artifactsStore.currentArtifact.name,
      route: `/organization/${route.params.organizationId}/orbit/${route.params.id}/collection/${route.params.collectionId}/artifacts/${route.params.artifactId}`,
    })
  }
  const modelsToCompare = typeof route.query.artifacts === 'object' ? route.query.artifacts : null
  if (modelsToCompare?.length) {
    const queryString = modelsToCompare.map((id) => `artifacts=${id}`).join('&')
    list.push({
      label: `Experiments comparison (${modelsToCompare.length})`,
      route: `/organization/${route.params.organizationId}/orbit/${route.params.id}/collection/${route.params.collectionId}/compare?${queryString}`,
    })
  }

  return list
})
</script>

<style scoped></style>
