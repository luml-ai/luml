<script setup lang="ts">
import { ref } from 'vue'
import { inputAttrs } from './controlAttrs'
import { NumberFieldRoot, NumberFieldInput } from 'reka-ui'
import type { ControlProps } from './types'
defineOptions({ inheritAttrs: false })
const props = defineProps<
  ControlProps & {
    id?: string
    name?: string
    min?: number
    max?: number
    step?: number
    useGrouping?: boolean
    readonly?: boolean
    suffix?: string
    onNumberInput?: (value: number | null) => void
  }
>()
const model = defineModel<number | null>()
const committed = ref<number | null>()

function onInput(event: Event): void {
  if (!props.onNumberInput) return
  // Feeding a draft back to Reka would reformat partial values like "1.".
  if (committed.value === undefined) committed.value = model.value ?? null
  const text = (event.target as HTMLInputElement).value.replaceAll(',', '').trim()
  const value = Number(text)
  props.onNumberInput(text && Number.isFinite(value) ? value : null)
}

function commit(value: number | null | undefined): void {
  committed.value = undefined
  model.value = value ?? null
}
</script>
<template>
  <NumberFieldRoot
    class="lui-control"
    :class="[$attrs.class, size, { fluid, disabled, invalid }]"
    :style="$attrs.style"
    :id="id"
    :name="name"
    :min="min"
    :max="max"
    :step="step"
    :disabled="disabled"
    :readonly="readonly"
    :format-options="{ useGrouping }"
    :model-value="committed === undefined ? (model ?? null) : committed"
    @update:model-value="commit"
  >
    <NumberFieldInput v-bind="inputAttrs($attrs, invalid)" @input="onInput" />
    <slot name="suffix">{{ suffix }}</slot>
  </NumberFieldRoot>
</template>
