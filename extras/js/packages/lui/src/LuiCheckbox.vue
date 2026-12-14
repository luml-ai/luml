<script setup lang="ts">
import { CheckboxRoot, CheckboxIndicator } from 'reka-ui'
import { Check } from '@lucide/vue'

const props = defineProps<{ value?: string | number; disabled?: boolean }>()
const model = defineModel<boolean | (string | number)[]>()

function update(checked: boolean | 'indeterminate'): void {
  const value = props.value
  if (value === undefined) {
    model.value = checked === true
    return
  }
  const list = Array.isArray(model.value) ? model.value : []
  model.value = checked ? [...list, value] : list.filter((item) => item !== value)
}
</script>

<template>
  <CheckboxRoot
    class="lui-choice lui-checkbox"
    :disabled="disabled"
    :value="value"
    :model-value="Array.isArray(model) ? value != null && model.includes(value) : !!model"
    @update:model-value="update"
  >
    <CheckboxIndicator as-child
      ><Check size="var(--p-checkbox-icon-size)" aria-hidden="true"
    /></CheckboxIndicator>
  </CheckboxRoot>
</template>

<style scoped>
.lui-checkbox {
  width: var(--p-checkbox-width);
  height: var(--p-checkbox-height);
  background: var(--p-checkbox-background);
  border: 1px solid var(--p-checkbox-border-color);
  border-radius: var(--p-checkbox-border-radius);
  box-shadow: var(--p-checkbox-shadow);
}
.lui-checkbox:hover {
  border-color: var(--p-checkbox-hover-border-color);
}
.lui-checkbox[data-state='checked'] {
  background: var(--p-checkbox-checked-background);
  border-color: var(--p-checkbox-checked-border-color);
  color: var(--p-checkbox-icon-checked-color);
}
</style>
