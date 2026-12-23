<template>
  <Tabs :value="route.name as string">
    <TabList :pt="tabsListPT">
      <OrganizationTab v-for="tab in items" :key="tab.label" v-bind="tab" />
      <ExtensionOutlet
        v-if="organizationStore.currentOrganization"
        name="organization-page-tabs"
        :organization-id="organizationStore.currentOrganization.id"
      />
    </TabList>
  </Tabs>
</template>

<script setup lang="ts">
import { Tabs, TabList } from 'primevue'
import { computed } from 'vue'
import { Users, Orbit, FolderDot, RadioTower, Puzzle, Lock } from '@lucide/vue'
import { useRoute } from 'vue-router'
import { useOrganizationStore } from '@/stores/organization'
import { PermissionEnum } from '@/lib/api/api.interfaces'
import ExtensionOutlet from '@/extensions/ExtensionOutlet.vue'
import OrganizationTab from './OrganizationTab.vue'

const tabsListPT = {
  tabList: { style: 'border-left: none; border-top: none; border-right: none;' },
}

const baseItems = [
  {
    label: 'Members',
    routeName: 'organization-members',
    icon: Users,
  },
  {
    label: 'Orbits',
    routeName: 'organization-orbits',
    icon: Orbit,
  },
  {
    label: 'Buckets',
    routeName: 'organization-buckets',
    icon: FolderDot,
  },
  {
    label: 'Relays',
    routeName: 'organization-relays',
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
      ? [{ label: 'Skills', routeName: 'organization-skills', icon: Puzzle }]
      : []),
    ...(permissions?.agent_secret?.includes(PermissionEnum.list)
      ? [{ label: 'Secrets', routeName: 'organization-secrets', icon: Lock }]
      : []),
  ]
})
</script>
