<template>
  <LuiTabs
    :items="items"
    :model-value="route.name as string"
    aria-label="Organization settings"
    @update:model-value="$router.push({ name: String($event) })"
  >
    <template #tab="{ item }">
      <component :is="item.icon" :size="14" />
      <span>{{ item.label }}</span>
    </template>
  </LuiTabs>
</template>

<script setup lang="ts">
import { LuiTabs } from '@luml/lui'
import { Users, Orbit, FolderDot, RadioTower } from '@lucide/vue'
import { useRoute } from 'vue-router'

const items = [
  {
    label: 'Members',
    value: 'organization-members',
    icon: Users,
  },
  {
    label: 'Orbits',
    value: 'organization-orbits',
    icon: Orbit,
  },
  {
    label: 'Buckets',
    value: 'organization-buckets',
    icon: FolderDot,
  },
  {
    label: 'Relays',
    value: 'organization-relays',
    icon: RadioTower,
  },
]

const route = useRoute()
</script>
