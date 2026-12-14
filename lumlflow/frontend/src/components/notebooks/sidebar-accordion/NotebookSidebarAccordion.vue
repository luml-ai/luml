<template>
  <LuiAccordion
    :items="list"
    class="bg-(--p-card-background) border border-surface rounded-lg shadow-(--p-card-shadow) overflow-hidden"
  >
    <template #header="{ item }">
      <div class="flex items-center gap-1 text-sm font-normal">
        <component :is="item.icon" :size="14" color="var(--p-text-muted-color)" />
        <span class="text-color">{{ item.label }}</span>
        <span v-if="item.count !== undefined" class="text-muted-color">({{ item.count }})</span>
      </div>
    </template>
    <template #default="{ item }">
      <component :is="item.component" />
    </template>
  </LuiAccordion>
</template>

<script setup lang="ts">
import { LuiAccordion } from '@luml/lui'
import { useSidebarSections } from './useSidebarSections'

const list = useSidebarSections()
</script>

<style scoped></style>
