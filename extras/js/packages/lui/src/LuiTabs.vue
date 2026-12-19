<script setup lang="ts" generic="T extends Choice">
import { computed } from 'vue'
import { TabsContent, TabsIndicator, TabsList, TabsRoot, TabsTrigger } from 'reka-ui'
import type { Choice } from './types'

const props = defineProps<{
  items: T[]
  ariaLabel?: string
  size?: 'small'
  lazy?: boolean
}>()
const model = defineModel<string | number>()
const active = computed(() => model.value ?? props.items.find((item) => !item.disabled)?.value)
</script>

<template>
  <TabsRoot
    class="lui-tabs"
    :model-value="active"
    :unmount-on-hide="lazy"
    @update:model-value="model = $event"
  >
    <TabsList class="list" :aria-label="ariaLabel">
      <TabsTrigger
        v-for="item in items"
        :key="item.value"
        class="tab"
        :class="size"
        :value="item.value"
        :disabled="item.disabled"
      >
        <slot name="tab" :item="item">{{ item.label }}</slot>
      </TabsTrigger>
      <TabsIndicator class="indicator" />
    </TabsList>
    <template v-if="$slots.default">
      <TabsContent v-for="item in items" :key="item.value" class="panel" :value="item.value">
        <slot :item="item" :active="active === item.value" />
      </TabsContent>
    </template>
  </TabsRoot>
</template>

<style scoped>
.list {
  position: relative;
  display: flex;
  overflow-x: auto;
  background: var(--p-tabs-tablist-background);
  box-shadow: inset 0 calc(-1 * var(--p-tabs-tablist-border-width))
    var(--p-tabs-tablist-border-color);
}
.indicator {
  position: absolute;
  left: 0;
  bottom: 0;
  height: var(--p-tabs-active-bar-height);
  width: var(--reka-tabs-indicator-size);
  transform: translateX(var(--reka-tabs-indicator-position));
  background: var(--p-tabs-active-bar-background);
  pointer-events: none;
}
@media (prefers-reduced-motion: no-preference) {
  .indicator {
    transition-property: transform, width;
    transition-duration: 250ms;
    transition-timing-function: cubic-bezier(0.35, 0, 0.25, 1);
  }
}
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
.panel {
  background: var(--p-tabs-tabpanel-background);
  color: var(--p-tabs-tabpanel-color);
  padding: 0.875rem 0;
}
.panel:focus-visible {
  outline: var(--p-tabs-tabpanel-focus-ring-width) solid var(--p-tabs-tabpanel-focus-ring-color);
  outline-offset: var(--p-tabs-tabpanel-focus-ring-offset);
}
</style>
