<template>
  <LuiAccordion
    class="border-t border-surface [--p-accordion-panel-border-width:0px]"
    :items="[{ value: 'lanes', label: 'Lanes' }]"
  >
    <template #header="{ item }">
      <div class="flex items-center gap-1 text-sm font-normal">
        <ListTree :size="14" color="var(--p-text-muted-color)" />
        <span class="text-color">{{ item.label }}</span>
        <span class="text-muted-color">({{ flowStore.branches.length }})</span>
      </div>
    </template>
    <NotebookLanesList />
    <div class="buttons">
      <CreateNewLane />
    </div>
  </LuiAccordion>
</template>

<script setup lang="ts">
import { ListTree } from '@lucide/vue'
import { LuiAccordion } from '@luml/lui'
import { useFlowStore } from '@/store/flow'
import NotebookLanesList from './NotebookLanesList.vue'
import CreateNewLane from './CreateNewLane.vue'

const flowStore = useFlowStore()
</script>

<style scoped>
@reference "@/assets/css/index.css";

.buttons {
  @apply flex items-center justify-between gap-2;
}
</style>
