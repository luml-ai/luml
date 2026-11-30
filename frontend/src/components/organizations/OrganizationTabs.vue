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
import { Users, Orbit, FolderDot, RadioTower } from '@lucide/vue'
import { useRoute } from 'vue-router'
import { useOrganizationStore } from '@/stores/organization'
import ExtensionOutlet from '@/extensions/ExtensionOutlet.vue'
import OrganizationTab from './OrganizationTab.vue'

const tabsListPT = {
  tabList: { style: 'border-left: none; border-top: none; border-right: none;' },
}

const items = [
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
</script>
