<script setup lang="ts">
import { TabsTrigger } from 'reka-ui'

defineProps<{ value: string | number; disabled?: boolean; size?: 'small' }>()
</script>
<template>
  <TabsTrigger class="tab" :class="size" :value="value" :disabled="disabled"><slot /></TabsTrigger>
</template>
<style scoped>
.tab {
  display: inline-flex;
  align-items: center;
  gap: var(--p-tabs-tab-gap);
  white-space: nowrap;
  font: inherit;
  font-weight: var(--p-tabs-tab-font-weight);
  color: var(--p-tabs-tab-color);
  background: var(--p-tabs-tab-background);
  padding: var(--p-tabs-tab-padding, 1rem 1.125rem);
  border: none;
  border-bottom: var(--p-tabs-tab-border-width) solid var(--p-tabs-tab-border-color);
  cursor: pointer;
}
.tab.small {
  gap: 0.375rem;
  padding: 0.25rem 0.5rem;
}
.tab:where(:hover:not(:disabled)) {
  color: var(--p-tabs-tab-hover-color);
  background: var(--p-tabs-tab-hover-background);
  border-color: var(--p-tabs-tab-hover-border-color);
}
.tab[data-state='active'] {
  color: var(--p-tabs-tab-active-color);
  background: var(--p-tabs-tab-active-background);
}
.tab:disabled {
  opacity: var(--p-disabled-opacity);
  cursor: default;
}
.tab:focus-visible {
  outline: var(--p-tabs-tab-focus-ring-width) solid var(--p-tabs-tab-focus-ring-color);
  outline-offset: var(--p-tabs-tab-focus-ring-offset);
}
</style>
