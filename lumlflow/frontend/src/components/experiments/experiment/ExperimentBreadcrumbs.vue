<template>
  <LuiBreadcrumb :items="breadcrumbs" class="pl-0!">
    <template #item="{ item }">
      <RouterLink :to="item.route">{{ item.label }}</RouterLink>
    </template>
  </LuiBreadcrumb>
</template>

<script setup lang="ts">
import type { Group } from '@/store/groups/groups.interface'
import { ROUTE_NAMES } from '@/router/router.const'
import { computed } from 'vue'
import { LuiBreadcrumb } from '@luml/lui'

interface Props {
  experiment: Group
}

const props = defineProps<Props>()

const breadcrumbs = computed(() => [
  { label: 'Experiment groups', route: { name: ROUTE_NAMES.HOME } },
  {
    label: props.experiment.name,
    route: { name: ROUTE_NAMES.EXPERIMENT, params: { groupId: props.experiment.id } },
  },
])
</script>

<style scoped></style>
