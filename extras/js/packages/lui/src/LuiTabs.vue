<script setup lang="ts" generic="T extends Choice">
import { computed } from 'vue'
import { TabsContent, TabsIndicator, TabsList, TabsRoot } from 'reka-ui'
import LuiTab from './LuiTab.vue'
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
      <LuiTab
        v-for="item in items"
        :key="item.value"
        :size="size"
        :value="item.value"
        :disabled="item.disabled"
      >
        <slot name="tab" :item="item">{{ item.label }}</slot>
      </LuiTab>
      <slot name="extra" />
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
