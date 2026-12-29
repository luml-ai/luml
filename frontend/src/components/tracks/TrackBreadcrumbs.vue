<template>
  <LuiBreadcrumb :items="breadcrumbs" style="padding-left: 0">
    <template #item="{ item }">
      <RouterLink :to="item.route">{{ item.label }}</RouterLink>
    </template>
  </LuiBreadcrumb>
</template>

<script setup lang="ts">
import type { TrackBreadcrumbsProps } from './tracks.interface'
import { computed } from 'vue'
import { LuiBreadcrumb } from '@luml/lui'
import { useRoute } from 'vue-router'

const props = defineProps<TrackBreadcrumbsProps>()

const route = useRoute()

const breadcrumbs = computed(() => [
  {
    label: 'Registry',
    route: {
      name: 'orbit-collections',
      params: { organizationId: route.params.organizationId, id: route.params.id },
    },
  },
  {
    label: 'Tracks',
    route: {
      name: 'orbit-tracks',
      params: { organizationId: route.params.organizationId, id: route.params.id },
    },
  },
  {
    label: props.trackName,
    route: {
      name: 'track',
      params: {
        organizationId: route.params.organizationId,
        id: route.params.id,
        trackId: props.trackId,
      },
    },
  },
])
</script>

<style scoped></style>
