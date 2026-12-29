<template>
  <div class="row">
    <div>
      <label :for="`field-${modelValue.id}`" class="label">
        Field
        <InfoIcon
          v-if="errors?.global"
          v-tooltip="errors.global"
          :size="12"
          color="var(--p-message-error-color)"
        />
      </label>
      <LuiSelect
        v-model="modelValue.field"
        :id="`field-${modelValue.id}`"
        placeholder="Choose field"
        fluid
        size="small"
        :options="fieldOptions"
        :invalid="!!errors?.field"
        @blur="emit('blur', 'field')"
      />
    </div>
    <div>
      <label :for="`operator-${modelValue.id}`" class="label">Operator</label>
      <LuiSelect
        v-model="modelValue.operator"
        :id="`operator-${modelValue.id}`"
        fluid
        size="small"
        :options="availableOperators"
        :invalid="!!errors?.operator"
        @blur="emit('blur', 'operator')"
      />
    </div>
    <div>
      <label :for="`value-${modelValue.id}`" class="label">Value</label>
      <LuiSelect
        v-if="fieldType === 'boolean'"
        v-model="modelValue.value"
        :id="`value-${modelValue.id}`"
        fluid
        size="small"
        :options="[
          { label: 'True', value: 'True' },
          { label: 'False', value: 'False' },
        ]"
        :invalid="!!errors?.value"
        @blur="emit('blur', 'value')"
      />
      <LuiInput
        v-else
        v-model="modelValue.value as string"
        :id="`value-${modelValue.id}`"
        placeholder="Put value"
        fluid
        size="small"
        :invalid="!!errors?.value"
        @blur="emit('blur', 'value')"
      />
    </div>
    <LuiButton
      v-if="removeAvailable"
      aria-label="Remove filter"
      variant="text"
      severity="secondary"
      class="button"
      @click="$emit('remove')"
    >
      <template #icon>
        <X :size="14" />
      </template>
    </LuiButton>
  </div>
</template>

<script setup lang="ts">
import type { FilterItem, FilterItemEmits, FilterItemProps } from './filter.interface'
import { LuiInput, LuiSelect, LuiButton, vTooltip } from '@luml/lui'
import { InfoIcon, X } from '@lucide/vue'
import { FILTER_OPERATORS } from './filter.const'
import { computed, watch } from 'vue'

const props = withDefaults(defineProps<FilterItemProps>(), {
  removeAvailable: true,
})

const emit = defineEmits<FilterItemEmits>()

const modelValue = defineModel<FilterItem>('modelValue', { required: true })

const fieldOptions = computed(() => {
  return props.fields.map((field) => ({ label: field.name, value: field.name }))
})

const fieldType = computed(() => {
  if (!modelValue.value.field) return null
  return props.fields.find((field) => field.name === modelValue.value.field)?.type
})

const availableOperators = computed(() => {
  if (!fieldType.value) return []
  return FILTER_OPERATORS.filter((operator) =>
    operator.availableTypes.includes(fieldType.value as string),
  )
})

watch(fieldType, () => {
  modelValue.value.value = null
})

watch(availableOperators, (newOperators) => {
  const selectedOperator = modelValue.value.operator
  if (!selectedOperator) return
  const selectedOperatorAvailable = newOperators.find(
    (operator) => operator.value === selectedOperator,
  )
  if (selectedOperatorAvailable) return
  modelValue.value.operator = null
})

watch(
  modelValue,
  () => {
    emit('clear-errors')
  },
  {
    deep: true,
  },
)
</script>

<style scoped>
.row {
  display: grid;
  grid-template-columns: 160px 120px 160px 35px;
  gap: 13px;
  align-items: flex-end;
}

.label {
  font-size: 14px;
  margin-bottom: 7px;
  display: inline-block;
  display: flex;
  align-items: center;
  gap: 4px;
}

.button {
  width: 27px;
  height: 27px;
}
</style>
