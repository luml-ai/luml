<template>
  <LuiTabs
    class="flow-route-tabs"
    :items="items"
    :model-value="activeLabel"
    aria-label="Experiment details"
    @update:model-value="select"
  >
    <template #tab="{ item }">
      <component :is="item.icon" :size="14" />
      <span>{{ item.label }}</span>
    </template>
  </LuiTabs>
</template>

<script setup lang="ts">
import { ROUTE_NAMES } from '@/router/router.const'
import { LayoutDashboard, Table2, Braces, Paperclip, ListTree } from '@lucide/vue'
import { LuiTabs } from '@luml/lui'
import { useRoute, useRouter } from 'vue-router'
import { computed } from 'vue'

const items = [
  {
    label: 'Overview',
    route: { name: ROUTE_NAMES.EXPERIMENT_OVERVIEW },
    icon: LayoutDashboard,
  },
  {
    label: 'Metrics',
    route: { name: ROUTE_NAMES.EXPERIMENT_METRICS },
    icon: Table2,
  },
  {
    label: 'Traces',
    route: { name: ROUTE_NAMES.EXPERIMENT_TRACES },
    icon: ListTree,
  },
  {
    label: 'Evals',
    route: { name: ROUTE_NAMES.EXPERIMENT_EVALS },
    icon: Braces,
  },
  {
    label: 'Attachments',
    route: { name: ROUTE_NAMES.EXPERIMENT_ATTACHMENTS },
    icon: Paperclip,
  },
].map((tab) => ({ ...tab, value: tab.label }))

// With a model the tabs switch local state, so they also work outside the experiment routes.
const model = defineModel<string>()

const route = useRoute()
const router = useRouter()

const activeLabel = computed(
  () => model.value ?? items.find((tab) => tab.route.name === route.name)?.label ?? '',
)

function select(value: string | number | undefined): void {
  const tab = items.find((item) => item.value === value)
  if (!tab) return
  if (model.value === undefined) router.push(tab.route)
  else model.value = tab.label
}
</script>
