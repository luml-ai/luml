<script setup lang="ts">
import {
  DropdownMenuRoot,
  DropdownMenuTrigger,
  DropdownMenuPortal,
  DropdownMenuContent,
} from 'reka-ui'
import MenuItems from './MenuItems.vue'
import type { MenuItem } from './menu'

defineOptions({ inheritAttrs: false })
withDefaults(
  defineProps<{
    model: readonly MenuItem[]
    align?: 'start' | 'center' | 'end'
    disabled?: boolean
  }>(),
  { align: 'start' },
)
defineEmits<{ select: [item: MenuItem] }>()
const open = defineModel<boolean>('open', { default: false })
</script>

<template>
  <DropdownMenuRoot v-model:open="open" :modal="false">
    <DropdownMenuTrigger as-child :disabled="disabled">
      <slot name="trigger" :open="open" />
    </DropdownMenuTrigger>
    <DropdownMenuPortal>
      <DropdownMenuContent
        v-bind="$attrs"
        class="lui-menu"
        :align="align"
        :side-offset="4"
        :collision-padding="4"
      >
        <slot name="start" />
        <MenuItems :model="model" @select="$emit('select', $event)">
          <template v-if="$slots.item" #item="props"><slot name="item" v-bind="props" /></template>
        </MenuItems>
      </DropdownMenuContent>
    </DropdownMenuPortal>
  </DropdownMenuRoot>
</template>
