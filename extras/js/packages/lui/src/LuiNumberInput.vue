<script setup lang="ts">
import { inputAttrs } from './controlAttrs'
import { NumberFieldRoot, NumberFieldInput } from 'reka-ui'
import type { ControlProps } from './types'
defineOptions({ inheritAttrs: false })
defineProps<
  ControlProps & {
    id?: string
    name?: string
    min?: number
    max?: number
    step?: number
    useGrouping?: boolean
    readonly?: boolean
    suffix?: string
  }
>()
const model = defineModel<number | null>()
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
    :model-value="model ?? null"
    @update:model-value="model = $event ?? null"
  >
    <NumberFieldInput v-bind="inputAttrs($attrs, invalid)" />
    <slot name="suffix">{{ suffix }}</slot>
  </NumberFieldRoot>
</template>
