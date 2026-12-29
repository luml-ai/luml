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
    <template #extra>
      <ExtensionOutlet
        v-if="organizationStore.currentOrganization"
        name="organization-page-tabs"
        :organization-id="organizationStore.currentOrganization.id"
      />
    </template>
  </LuiTabs>
</template>

<script setup lang="ts">
import { LuiTabs } from '@luml/lui'
import { computed } from 'vue'
import { Users, Orbit, FolderDot, RadioTower, Puzzle, Lock } from '@lucide/vue'
import { useRoute } from 'vue-router'
import { useOrganizationStore } from '@/stores/organization'
import { PermissionEnum } from '@/lib/api/api.interfaces'
import ExtensionOutlet from '@/extensions/ExtensionOutlet.vue'

const baseItems = [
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
const organizationStore = useOrganizationStore()

const items = computed(() => {
  const permissions = organizationStore.currentOrganization?.permissions
  return [
    ...baseItems,
    ...(permissions?.skill?.includes(PermissionEnum.list)
      ? [{ label: 'Skills', value: 'organization-skills', icon: Puzzle }]
      : []),
    ...(permissions?.agent_secret?.includes(PermissionEnum.list)
      ? [{ label: 'Secrets', value: 'organization-secrets', icon: Lock }]
      : []),
  ]
})
</script>
