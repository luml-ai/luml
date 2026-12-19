<template>
  <LuiTabs
    style="--p-tabs-tab-padding: 1rem 1.125rem calc(1rem - var(--p-tabs-tab-border-width))"
    :items="items"
    :model-value="$route.name as string"
    @update:model-value="$router.push({ name: String($event) })"
  >
    <template #tab="{ item }">
      <component :is="item.icon" :size="14" />
      {{ item.label }}
    </template>
  </LuiTabs>
</template>

<script setup lang="ts">
import { LuiTabs } from '@luml/lui'
import { Folders, TrainTrack } from '@lucide/vue'

const items = [
  {
    label: 'Collections',
    value: 'orbit-collections',
    icon: Folders,
  },
  {
    label: 'Tracks',
    value: 'orbit-tracks',
    icon: TrainTrack,
  },
]
</script>
