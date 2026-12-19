<template>
  <LuiTabs
    class="flow-route-tabs"
    :items="items"
    :model-value="currentRouteName"
    aria-label="Home"
    @update:model-value="$router.push({ name: String($event) })"
  >
    <template #tab="{ item }">
      <component :is="item.icon" :size="14" />
      <span>{{ item.label }}</span>
    </template>
  </LuiTabs>
</template>

<script setup lang="ts">
import { ROUTE_NAMES } from '@/router/router.const'
import { FlaskConical, Notebook } from '@lucide/vue'
import { LuiTabs } from '@luml/lui'
import { useRoute } from 'vue-router'
import { computed } from 'vue'

const items = [
  {
    label: 'Experiments',
    value: ROUTE_NAMES.EXPERIMENTS,
    icon: FlaskConical,
  },
  {
    label: 'Notebooks',
    value: ROUTE_NAMES.WORKSPACES,
    icon: Notebook,
  },
]

const route = useRoute()

const currentRouteName = computed(() => route.name as string)
</script>
