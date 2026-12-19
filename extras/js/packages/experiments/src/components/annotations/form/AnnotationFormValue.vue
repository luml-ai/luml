<template>
  <LuiField
    v-slot="{ field: { modelValue, 'onUpdate:modelValue': update, ...attrs } }"
    name="value"
    label="Value"
  >
    <LuiSegmentedControl
      v-if="type === AnnotationValueType.BOOL"
      v-bind="attrs"
      :model-value="String(modelValue)"
      :options="VALUE_OPTIONS"
      @update:model-value="update($event === 'true')"
    >
      <template #default="{ option }">
        <component
          :is="VALUE_ICONS[option.value as 'true' | 'false'].icon"
          :color="VALUE_ICONS[option.value as 'true' | 'false'].iconColor"
          :size="16"
        />
        {{ option.label }}
      </template>
    </LuiSegmentedControl>
    <LuiInput
      v-else-if="type === AnnotationValueType.STRING"
      v-bind="attrs"
      :model-value="modelValue"
      placeholder="Enter a value"
      @update:model-value="update"
    />
    <LuiNumberInput
      v-else
      v-bind="attrs"
      :model-value="modelValue"
      placeholder="Enter a value"
      @update:model-value="update"
    />
  </LuiField>
</template>

<script setup lang="ts">
import { LuiField, LuiInput, LuiNumberInput, LuiSegmentedControl } from '@luml/lui'
import { AnnotationValueType } from '../annotations.interface'
import { VALUE_OPTIONS, VALUE_ICONS } from './data'

defineProps<{ type: AnnotationValueType }>()
</script>
