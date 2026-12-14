<script setup lang="ts">
import { ToggleGroupRoot, ToggleGroupItem } from 'reka-ui'
import type { Choice } from './types'
defineProps<{
  options: Choice[]
  size?: 'small'
  disabled?: boolean
  allowEmpty?: boolean
  fluid?: boolean
}>()
const model = defineModel<string | number | null>()
</script>
<template>
  <ToggleGroupRoot
    type="single"
    :model-value="model ?? null"
    :disabled="disabled"
    class="lui-segments"
    :class="[size, { fluid }]"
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
</style>
