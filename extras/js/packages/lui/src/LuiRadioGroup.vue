<script setup lang="ts">
import { RadioGroupRoot, RadioGroupItem, RadioGroupIndicator } from 'reka-ui'
import type { Choice } from './types'
defineProps<{ options: Choice[]; disabled?: boolean }>()
const model = defineModel<string | number | null>()
</script>
<template>
  <RadioGroupRoot
    :model-value="model ?? null"
    :disabled="disabled"
    class="lui-radios"
    @update:model-value="
      (value) => {
        if (typeof value === 'string' || typeof value === 'number') model = value
      }
    "
  >
    <label v-for="option in options" :key="option.value">
      <RadioGroupItem class="lui-choice radio" :value="option.value" :disabled="option.disabled">
        <RadioGroupIndicator class="dot" force-mount />
      </RadioGroupItem>
      <slot :option="option">{{ option.label }}</slot>
    </label>
  </RadioGroupRoot>
</template>
<style scoped>
.lui-radios,
label {
  display: flex;
  align-items: center;
  gap: var(--p-button-gap);
}
.lui-radios {
  flex-wrap: wrap;
  gap: var(--p-form-field-padding-y);
}
.radio {
  width: var(--p-radiobutton-width);
  height: var(--p-radiobutton-height);
  border: 1px solid var(--p-radiobutton-border-color);
  background: var(--p-radiobutton-background);
  border-radius: 50%;
}
.radio[data-state='checked'] {
  background: var(--p-radiobutton-checked-background);
  border-color: var(--p-radiobutton-checked-border-color);
}
.dot {
  width: var(--p-radiobutton-icon-size);
  height: var(--p-radiobutton-icon-size);
  background: var(--p-radiobutton-icon-checked-color);
  border-radius: 50%;
}
.dot[data-state='unchecked'] {
  scale: 0;
}
@media (prefers-reduced-motion: no-preference) {
  .dot {
    transition: scale var(--p-transition-duration);
  }
}
</style>
