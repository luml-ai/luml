<script setup lang="ts">
import { Copy, Download, FileText, Pin } from '@lucide/vue'
import { ref } from 'vue'
import LuiButton from '../src/LuiButton.vue'
import LuiContextMenu from '../src/LuiContextMenu.vue'
import LuiMenu from '../src/LuiMenu.vue'
import LuiPopover from '../src/LuiPopover.vue'
import LuiSplitButton from '../src/LuiSplitButton.vue'
import type { MenuItem } from '../src/menu'

const pinned = ref(false)
const result = ref('')
const actions: MenuItem[] = [
  { label: 'Duplicate report', icon: Copy, command: () => (result.value = 'Report duplicated') },
  {
    label: 'Archive report',
    disabled: () => pinned.value,
    command: () => (result.value = 'Report archived'),
  },
  { separator: true },
  { label: 'Pin report', icon: Pin, visible: () => !pinned.value, command: () => pin(true) },
  { label: 'Unpin report', icon: Pin, visible: () => pinned.value, command: () => pin(false) },
]
const formats: MenuItem[] = [
  { label: 'Export CSV', icon: FileText, command: () => (result.value = 'CSV exported') },
  { label: 'Export JSON', icon: FileText, command: () => (result.value = 'JSON exported') },
]

function pin(value: boolean): void {
  pinned.value = value
  result.value = value ? 'Report pinned' : 'Report unpinned'
}
</script>

<template>
  <section>
    <h3>Menus, split button and popover</h3>
    <div class="examples">
      <LuiMenu :model="actions">
        <template #trigger><LuiButton label="Report actions" severity="secondary" /></template>
      </LuiMenu>
      <LuiContextMenu :model="actions" aria-label="Report options">
        <template #trigger><div tabindex="0" class="target">Right-click this report</div></template>
      </LuiContextMenu>
      <LuiSplitButton
        label="Export CSV"
        menu-label="Export formats"
        :model="formats"
        @click="result = 'CSV exported'"
      >
        <template #icon><Download size="1em" /></template>
      </LuiSplitButton>
      <LuiPopover>
        <template #trigger><LuiButton label="Report details" variant="outlined" /></template>
        <template #default="{ close }">
          <div class="examples">
            <span>12 columns, 150 rows</span>
            <LuiButton size="small" label="Done" @click="close" />
          </div>
        </template>
      </LuiPopover>
      <output>{{ result }}</output>
    </div>
  </section>
</template>

<style scoped>
h3 {
  font-size: var(--p-app-lg-font-size);
}
.examples {
  display: flex;
  gap: 1rem;
  align-items: center;
  flex-wrap: wrap;
}
.target {
  padding: 0.5rem 1rem;
  border: 1px dashed var(--p-content-border-color);
  border-radius: var(--p-menu-border-radius);
  cursor: context-menu;
}
</style>
