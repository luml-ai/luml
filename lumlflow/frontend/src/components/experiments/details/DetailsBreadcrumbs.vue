<template>
  <LuiBreadcrumb :items="breadcrumbs" class="pl-0!">
    <template #item="{ item }">
      <RouterLink :to="item.route">{{ item.label }}</RouterLink>
    </template>
  </LuiBreadcrumb>
</template>

<script setup lang="ts">
import { ROUTE_NAMES } from '@/router/router.const'
import { computed } from 'vue'
import { LuiBreadcrumb } from '@luml/lui'

interface Props {
  groupName: string
  groupId: string
  experimentName: string
  experimentId: string
}

const props = defineProps<Props>()

const breadcrumbs = computed(() => [
  { label: 'Groups', route: { name: ROUTE_NAMES.HOME } },
  {
    label: props.groupName,
    route: { name: ROUTE_NAMES.EXPERIMENT, params: { groupId: props.groupId } },
  },
  {
    label: props.experimentName,
    route: {
      name: ROUTE_NAMES.EXPERIMENT_OVERVIEW,
      params: { groupId: props.groupId, experimentId: props.experimentId },
    },
  },
])
</script>

<style scoped></style>
