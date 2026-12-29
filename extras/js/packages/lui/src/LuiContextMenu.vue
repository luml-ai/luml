<script setup lang="ts">
import { ContextMenuRoot, ContextMenuTrigger, ContextMenuPortal, ContextMenuContent } from 'reka-ui'
import MenuItems from './MenuItems.vue'
import type { MenuItem } from './menu'

defineOptions({ inheritAttrs: false })
defineProps<{ model: readonly MenuItem[]; disabled?: boolean }>()
defineEmits<{ select: [item: MenuItem] }>()
const open = defineModel<boolean>('open', { default: false })
</script>

<template>
  <ContextMenuRoot v-model:open="open" :modal="false">
    <ContextMenuTrigger as-child :disabled="disabled">
      <slot name="trigger" :open="open" />
    </ContextMenuTrigger>
    <ContextMenuPortal>
      <ContextMenuContent v-bind="$attrs" class="lui-menu lui-context-menu" :collision-padding="4">
        <MenuItems context :model="model" @select="$emit('select', $event)">
          <template v-if="$slots.item" #item="props"><slot name="item" v-bind="props" /></template>
        </MenuItems>
      </ContextMenuContent>
    </ContextMenuPortal>
  </ContextMenuRoot>
</template>

<style>
.lui-context-menu {
  background: var(--p-contextmenu-background);
  color: var(--p-contextmenu-color);
  border-color: var(--p-contextmenu-border-color);
  border-radius: var(--p-contextmenu-border-radius);
  box-shadow: var(--p-contextmenu-shadow);
}
</style>
