<template>
  <LuiMenu :model="items" class="options-menu">
    <template #trigger>
      <button type="button" class="options" aria-label="Annotation options" @click.stop>
        <EllipsisVertical :size="14" color="var(--p-button-text-secondary-color)" />
      </button>
    </template>
    <template #item="{ item }">
      <span :class="{ danger: item.label === 'Delete' }">{{ item.label }}</span>
    </template>
  </LuiMenu>
</template>

<script setup lang="ts">
import { EllipsisVertical } from '@lucide/vue'
import { LuiMenu, type MenuItem } from '@luml/lui'

const emit = defineEmits<{ edit: []; delete: [] }>()

const items: MenuItem[] = [
  { label: 'Edit', command: () => emit('edit') },
  { label: 'Delete', command: () => emit('delete') },
]
</script>

<style scoped>
.options {
  padding: 0;
  border: none;
  background: none;
  cursor: pointer;
}

.options-menu {
  background-color: var(--p-card-background);
}

.danger {
  color: var(--p-button-outlined-warn-color);
}
</style>
