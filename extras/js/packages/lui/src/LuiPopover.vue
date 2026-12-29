<script setup lang="ts">
import { watch } from 'vue'
import {
  PopoverRoot,
  PopoverAnchor,
  PopoverTrigger,
  PopoverPortal,
  PopoverContent,
  PopoverArrow,
} from 'reka-ui'

defineOptions({ inheritAttrs: false })
withDefaults(
  defineProps<{
    side?: 'top' | 'right' | 'bottom' | 'left'
    align?: 'start' | 'center' | 'end'
    arrow?: boolean
    appendTo?: 'body' | 'self'
  }>(),
  { side: 'bottom', align: 'start', arrow: true, appendTo: 'body' },
)
const emit = defineEmits<{ show: []; hide: [] }>()
const open = defineModel<boolean>('open', { default: false })
watch(open, (value) => (value ? emit('show') : emit('hide')))
</script>

<template>
  <PopoverRoot v-model:open="open">
    <PopoverAnchor v-if="$slots.anchor" as-child><slot name="anchor" /></PopoverAnchor>
    <PopoverTrigger v-else as-child>
      <slot name="trigger" :open="open" />
    </PopoverTrigger>
    <PopoverPortal :disabled="appendTo === 'self'">
      <PopoverContent
        v-bind="$attrs"
        class="lui-popover"
        :side="side"
        :align="align"
        :side-offset="4"
        :collision-padding="4"
      >
        <PopoverArrow v-if="arrow" class="lui-popover-arrow" :width="16" :height="8" />
        <div class="lui-popover-content">
          <slot :close="() => (open = false)" />
        </div>
      </PopoverContent>
    </PopoverPortal>
  </PopoverRoot>
</template>

<style>
.lui-popover {
  z-index: 1000;
  box-sizing: border-box;
  max-width: var(--reka-popover-content-available-width);
  background: var(--p-popover-background);
  color: var(--p-popover-color);
  border: 1px solid var(--p-popover-border-color);
  border-radius: var(--p-popover-border-radius);
  box-shadow: var(--p-popover-shadow);
}
.lui-popover-content {
  box-sizing: border-box;
  max-height: var(--reka-popover-content-available-height);
  overflow: auto;
  padding: var(--p-popover-content-padding);
}
.lui-popover-arrow {
  fill: var(--p-popover-background);
  stroke: var(--p-popover-border-color);
}
</style>
