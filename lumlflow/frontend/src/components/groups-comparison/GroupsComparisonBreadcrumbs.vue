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

const breadcrumbs = computed(() => [
  { label: 'Experiment groups', route: { name: ROUTE_NAMES.HOME } },
])
</script>

<style scoped></style>
