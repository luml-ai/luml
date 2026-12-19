<template>
  <!-- eslint-disable vue/no-mutating-props -- editor mutates the shared reactive node-field object in place -->
  <div class="field">
    <header class="field-header">
      <h4 class="field-type">{{ typeLabel ? typeLabel : data.variant }}</h4>
      <div class="field-actives">
        <LuiButton
          :severity="data.variadic ? 'primary' : 'secondary'"
          rounded
          variant="text"
          aria-label="Set as List"
          :aria-pressed="data.variadic"
          v-tooltip.top="'Set as List'"
          class="filed-actives-button"
          @click="onVariadicClick"
        >
          <template #icon>
            <brackets width="14" height="14" />
          </template>
        </LuiButton>
        <span class="divider"></span>
        <LuiButton
          severity="secondary"
          rounded
          variant="text"
          class="filed-actives-button"
          aria-label="Delete field"
          @click="onTrashClick"
        >
          <template #icon>
            <trash width="14" height="14" />
          </template>
        </LuiButton>
      </div>
    </header>
    <div class="field-body">
      <LuiSelect
        v-model="data.type"
        :options="options"
        size="small"
        placeholder="Data type"
        class="select"
      />
      <div class="input-wrapper">
        <LuiInput
          v-model="data.value"
          placeholder="Field name"
          size="small"
          class="input"
          :invalid="isDuplicate && showError"
          @focus="emit('focus')"
          @blur="emit('blur')"
        />
        <LuiFieldError
          :message="isDuplicate && showError ? 'Not a unique name' : undefined"
          class="error"
        />
      </div>
    </div>
  </div>
</template>

<script setup lang="ts">
import { LuiButton, LuiInput, LuiFieldError, LuiSelect } from '@luml/lui'
import { Brackets, Trash } from '@lucide/vue'
import { PromptFieldTypeEnum, type NodeField } from '../../interfaces'

type Props = {
  data: NodeField
  typeLabel?: string
  isDuplicate: boolean
  showError: boolean
}
type Emits = {
  delete: []
  focus: []
  blur: []
}

const props = defineProps<Props>()
const emit = defineEmits<Emits>()

const options = [
  { label: PromptFieldTypeEnum.string, value: 'string' },
  { label: PromptFieldTypeEnum.integer, value: 'integer' },
  { label: PromptFieldTypeEnum.float, value: 'float' },
]

function onVariadicClick() {
  // eslint-disable-next-line vue/no-mutating-props -- shared reactive node-field object is mutated in place by design
  props.data.variadic = !props.data.variadic
}
function onTrashClick() {
  emit('delete')
}
</script>

<style scoped>
.field {
  padding: 8px;
  border-radius: 8px;
  background-color: var(--p-badge-secondary-background);
}
.field-header {
  display: flex;
  align-items: center;
  justify-content: space-between;
  margin-bottom: 12px;
}
.field-type {
  text-transform: uppercase;
  font-size: 12px;
  font-weight: 500;
}
.field-actives {
  display: flex;
  gap: 8px;
  align-items: center;
}
.filed-actives-button {
  width: 16px;
  height: 16px;
  padding: 0;
}
.divider {
  width: 1px;
  flex: 0 0 1px;
  height: 16px;
  background-color: var(--p-divider-border-color);
}
.field-body {
  display: flex;
  align-items: flex-start;
  gap: 4px;
}
.select {
  flex: 0 0 111px;
}
.input-wrapper {
  flex: 1 1 auto;
}
.input {
  width: 100%;
}
.error {
  font-size: 12px;
  padding-top: 7px;
  line-height: 1.75;
}
</style>
