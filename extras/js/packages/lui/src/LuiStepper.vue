<script setup lang="ts">
import {
  StepperIndicator,
  StepperItem,
  StepperRoot,
  StepperSeparator,
  StepperTitle,
  StepperTrigger,
} from 'reka-ui'
import type { StepItem } from './navigation'

const props = defineProps<{ items: StepItem[]; linear?: boolean }>()
const step = defineModel<number>({ default: 1 })

function activate(target: number | undefined): void {
  if (target === undefined) return
  const item = props.items[target - 1]
  if (!item || item.disabled || (props.linear && target > step.value + 1)) return
  step.value = target
}
</script>

<template>
  <StepperRoot
    class="lui-stepper"
    :model-value="step"
    :linear="linear"
    @update:model-value="activate"
  >
    <div class="steps">
      <StepperItem
        v-for="(item, index) in items"
        :key="index"
        class="step"
        :step="index + 1"
        :disabled="item.disabled"
      >
        <StepperTrigger class="trigger">
          <StepperIndicator class="number" aria-hidden="true">{{ index + 1 }}</StepperIndicator>
          <StepperTitle as="span">
            <slot name="title" :item="item" :step="index + 1">{{ item.label }}</slot>
          </StepperTitle>
        </StepperTrigger>
        <StepperSeparator v-if="index < items.length - 1" class="separator" />
      </StepperItem>
    </div>
    <div v-if="$slots.default" class="panel">
      <slot :step="step" :activate="activate" />
    </div>
  </StepperRoot>
</template>

<style scoped>
.steps,
.step,
.trigger {
  display: flex;
  align-items: center;
}
.steps {
  overflow-x: auto;
}
.step {
  gap: var(--p-stepper-step-gap);
  padding: var(--p-stepper-step-padding);
}
.step:not(:last-child),
.separator {
  flex: 1;
}
.separator {
  min-width: var(--p-stepper-step-gap);
  height: var(--p-stepper-separator-size);
  background: var(--p-stepper-separator-background);
}
.separator[data-state='completed'] {
  background: var(--p-stepper-separator-active-background);
}
.trigger {
  gap: var(--p-stepper-step-header-gap);
  border: none;
  border-radius: var(--p-stepper-step-header-border-radius);
  background: var(--p-transparent);
  padding: 0;
  white-space: nowrap;
  font: inherit;
  font-weight: var(--p-stepper-step-title-font-weight);
  color: var(--p-stepper-step-title-color);
  cursor: pointer;
}
.trigger:disabled {
  opacity: var(--p-disabled-opacity);
  cursor: default;
}
.trigger:focus-visible {
  outline: var(--p-stepper-step-header-focus-ring-width) solid
    var(--p-stepper-step-header-focus-ring-color);
  outline-offset: var(--p-stepper-step-header-focus-ring-offset);
}
.number {
  display: grid;
  place-items: center;
  box-sizing: border-box;
  width: var(--p-stepper-step-number-size);
  height: var(--p-stepper-step-number-size);
  border: 1px solid var(--p-stepper-step-number-border-color);
  border-radius: var(--p-stepper-step-number-border-radius);
  background: var(--p-stepper-step-number-background);
  color: var(--p-stepper-step-number-color);
  font-size: var(--p-stepper-step-number-font-size);
  font-weight: var(--p-stepper-step-number-font-weight);
  box-shadow: var(--p-stepper-step-number-shadow);
}
.trigger:not([data-state='inactive']) {
  color: var(--p-stepper-step-title-active-color);
}
.trigger:not([data-state='inactive']) .number {
  color: var(--p-stepper-step-number-active-color);
  background: var(--p-stepper-step-number-active-background);
  border-color: var(--p-stepper-step-number-active-border-color);
}
.panel {
  background: var(--p-stepper-steppanel-background);
  color: var(--p-stepper-steppanel-color);
  padding: var(--p-stepper-step-gap) var(--p-stepper-step-padding);
}
</style>
