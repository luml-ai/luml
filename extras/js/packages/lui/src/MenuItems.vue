<script setup lang="ts">
import { ContextMenuItem, DropdownMenuItem } from 'reka-ui'
import type { MenuItem } from './menu'

defineProps<{ model: readonly MenuItem[]; context?: boolean }>()
const emit = defineEmits<{ select: [item: MenuItem] }>()

function evaluate(condition: boolean | (() => boolean)): boolean {
  return typeof condition === 'function' ? condition() : condition
}

function select(item: Exclude<MenuItem, { separator: true }>): void {
  item.command?.()
  emit('select', item)
}
</script>

<template>
  <template v-for="(item, index) in model" :key="index">
    <div v-if="item.separator" class="lui-menu-separator" role="separator" />
    <component
      :is="context ? ContextMenuItem : DropdownMenuItem"
      v-else-if="evaluate(item.visible ?? true)"
      class="lui-menu-item"
      :text-value="item.label"
      :disabled="evaluate(item.disabled ?? false)"
      @select="select(item)"
    >
      <slot name="item" :item="item">
        <component v-if="item.icon" :is="item.icon" size="1em" aria-hidden="true" />
        {{ item.label }}
      </slot>
    </component>
  </template>
</template>

<style>
.lui-menu {
  z-index: 1000;
  box-sizing: border-box;
  min-width: min(12.5rem, var(--reka-popper-available-width));
  max-width: var(--reka-popper-available-width);
  max-height: var(--reka-popper-available-height);
  overflow: auto;
  display: flex;
  flex-direction: column;
  gap: var(--p-menu-list-gap);
  padding: 0.25rem;
  color: var(--p-menu-color);
  background: var(--p-menu-background);
  border: 1px solid var(--p-menu-border-color);
  border-radius: var(--p-menu-border-radius);
  box-shadow: var(--p-menu-shadow);
}
.lui-menu-item {
  display: flex;
  align-items: center;
  gap: var(--p-menu-item-gap);
  padding: 0.5rem 0.75rem;
  border-radius: var(--p-menu-item-border-radius);
  color: var(--p-menu-item-color);
  cursor: pointer;
  outline: none;
}
.lui-menu-item > svg {
  color: var(--p-menu-item-icon-color);
}
.lui-menu-item[data-highlighted] {
  background: var(--p-menu-item-focus-background);
  color: var(--p-menu-item-focus-color);
}
.lui-menu-item[data-highlighted] > svg {
  color: var(--p-menu-item-icon-focus-color);
}
.lui-menu-item[data-disabled] {
  opacity: var(--p-disabled-opacity);
  cursor: default;
}
.lui-menu-separator {
  border-top: 1px solid var(--p-menu-separator-border-color);
}
</style>
