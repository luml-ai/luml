<template>
  <LuiTabs
    :model-value="modelValue"
    :items="items"
    size="small"
    aria-label="Cell content"
    @update:model-value="modelValue = String($event)"
  >
    <template #tab="{ item }">
      <component :is="item.icon" :size="14" />
      <span>{{ item.label }}</span>
    </template>
  </LuiTabs>
</template>

<script setup lang="ts">
import type { NotebookCellTabsProps } from '@/components/notebooks/cell/cell.interface'
import { computed } from 'vue'
import { LuiTabs } from '@luml/lui'

const props = defineProps<NotebookCellTabsProps>()
const modelValue = defineModel<string>({ required: true })
const items = computed(() => props.tabs.map(({ id, label, icon }) => ({ value: id, label, icon })))
</script>
