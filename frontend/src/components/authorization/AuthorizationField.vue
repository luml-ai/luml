<template>
  <LuiField
    v-slot="{ field }"
    :name="name"
    :label="label"
    floating
    :validate-on-value-update="false"
    class="auth-field"
  >
    <LuiInput
      v-bind="field"
      :type="type"
      :toggle-mask="type === 'password'"
      autocomplete="off"
      fluid
    >
      <template v-if="clearable" #suffix>
        <button
          type="button"
          class="clear"
          :aria-label="'Clear ' + label"
          @mousedown.prevent
          @click="field['onUpdate:modelValue']('')"
        >
          <X :size="14" />
        </button>
      </template>
    </LuiInput>
  </LuiField>
</template>

<script setup lang="ts">
import { LuiField, LuiInput } from '@luml/lui'
import { X } from '@lucide/vue'

defineProps<{
  name: string
  label: string
  type?: 'text' | 'email' | 'password'
  clearable?: boolean
}>()
</script>

<style scoped>
.auth-field {
  gap: 7px;
}
.clear {
  display: none;
  cursor: pointer;
  color: var(--p-form-field-icon-color);
}
.auth-field:focus-within .clear {
  display: flex;
}
</style>
