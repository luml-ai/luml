<template>
  <LuiTabs
    :items="tabsStore.tabs"
    :model-value="tabsStore.activeTab"
    @update:model-value="tabsStore.setActiveTab($event as TabKey)"
  />
</template>

<script setup lang="ts">
import { LuiTabs } from '@luml/lui'
import { useTabsStore } from '@/store/tabs'
import type { TabKey } from '@/types/tabs'

const tabsStore = useTabsStore()
</script>
