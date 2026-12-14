<script setup lang="ts">
import { useId } from 'vue'
import { Field } from 'vee-validate'
import LuiMessage from './LuiMessage.vue'

defineProps<{ name: string; label?: string; floating?: boolean }>()
const id = useId()
</script>

<template>
  <Field v-slot="{ value, handleChange, handleBlur, errorMessage }" :name="name">
    <div
      class="lui-field"
      :class="{ floating, filled: value != null && value !== '', invalid: !!errorMessage }"
    >
      <label v-if="label" :for="id" :id="id + '-label'">{{ label }}</label>
      <slot
        :field="{
          id,
          name,
          modelValue: value,
          'onUpdate:modelValue': handleChange,
          onBlur: handleBlur,
          'aria-labelledby': label ? id + '-label' : undefined,
          'aria-invalid': !!errorMessage,
          'aria-describedby': errorMessage ? id + '-error' : undefined,
        }"
      />
      <LuiMessage
        v-if="errorMessage"
        :id="id + '-error'"
        variant="simple"
        size="small"
        severity="error"
        >{{ errorMessage }}</LuiMessage
      >
    </div>
  </Field>
</template>
<style scoped>
.lui-field {
  display: flex;
  flex-direction: column;
  gap: var(--p-message-content-gap);
  min-width: 0;
}

.floating {
  position: relative;
}
.floating label {
  position: absolute;
  z-index: 1;
  top: var(--p-inputtext-padding-y);
  left: 0.75rem;
  color: var(--p-float-label-color);
  cursor: text;
}
.floating:focus-within label,
.floating.filled label {
  top: 0;
  transform: translateY(-50%);
  background: var(--p-inputtext-background);
  padding: 0 0.25rem;
  font-size: var(--p-app-sm-font-size);
  color: var(--p-float-label-focus-color);
}
.floating.invalid label {
  color: var(--p-float-label-invalid-color);
}
</style>
