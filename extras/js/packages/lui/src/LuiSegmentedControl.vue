<script setup lang="ts">
import { ToggleGroupRoot, ToggleGroupItem } from 'reka-ui'
import type { Choice } from './types'
defineProps<{
  options: Choice[]
  size?: 'small'
  disabled?: boolean
  allowEmpty?: boolean
  fluid?: boolean
  joined?: boolean
}>()
const model = defineModel<string | number | null>()
</script>
<template>
  <ToggleGroupRoot
    type="single"
    :model-value="model ?? null"
    :disabled="disabled"
    class="lui-segments"
    :class="[size, { fluid, joined }]"
    @update:model-value="
      (value) => {
        if (typeof value === 'string' || typeof value === 'number') model = value
        else if (allowEmpty) model = null
      }
    "
  >
    <ToggleGroupItem
      v-for="option in options"
      :key="option.value"
      class="lui-toggle"
      :value="option.value"
      :disabled="option.disabled"
    >
      <span
        ><slot :option="option">{{ option.label }}</slot></span
      >
    </ToggleGroupItem>
  </ToggleGroupRoot>
</template>
<style scoped>
.fluid {
  width: 100%;
  box-sizing: border-box;
}
.joined {
  padding: 0;
  background: var(--p-transparent);
}
.joined > .lui-toggle {
  flex: 0 1 auto;
  padding: var(--p-togglebutton-figma-padding-y) var(--p-togglebutton-figma-padding-x);
  overflow: hidden;
  border: 1px solid var(--p-togglebutton-border-color);
  border-radius: 0;
}
.joined.fluid > .lui-toggle {
  flex: 1;
}
.joined > .lui-toggle:not(:first-child) {
  border-inline-start: none;
}
.joined > .lui-toggle:first-child {
  border-start-start-radius: var(--p-selectbutton-border-radius);
  border-end-start-radius: var(--p-selectbutton-border-radius);
}
.joined > .lui-toggle:last-child {
  border-start-end-radius: var(--p-selectbutton-border-radius);
  border-end-end-radius: var(--p-selectbutton-border-radius);
}
.joined > .lui-toggle > span {
  border-radius: var(--p-togglebutton-border-radius);
}
</style>
