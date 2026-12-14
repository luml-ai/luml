<script setup lang="ts">
import { useId } from 'vue'
import { Field } from 'vee-validate'
import LuiMessage from './LuiMessage.vue'

withDefaults(
  defineProps<{
    name: string
    label?: string
    floating?: boolean
    validateOnValueUpdate?: boolean
  }>(),
  { validateOnValueUpdate: true },
)
const id = useId()
</script>

<template>
  <div class="lui-field" :class="{ floating }">
    <Field v-slot="{ value, handleChange, handleInput, handleBlur, errorMessage }" :name="name">
      <label
        v-if="label"
        :for="id"
        :id="id + '-label'"
        :class="{ filled: value != null && value !== '', invalid: !!errorMessage }"
        >{{ label }}</label
      >
      <slot
        :field="{
          id,
          name,
          modelValue: value,
          'onUpdate:modelValue': validateOnValueUpdate ? handleChange : handleInput,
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
    </Field>
  </div>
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
  display: grid;
  grid-template-columns: minmax(0, 1fr);
}
.floating label {
  position: absolute;
  grid-row: 1 / 2;
  z-index: 1;
  top: 50%;
  transform: translateY(-50%);
  left: 0.75rem;
  font-weight: 500;
  line-height: 1;
  color: var(--p-float-label-color);
  cursor: text;
}
.floating:focus-within label,
.floating label.filled {
  top: 0;
  background: var(--p-inputtext-background);
  padding: 0 0.25rem;
  font-size: var(--p-app-sm-font-size);
  color: var(--p-float-label-focus-color);
}
.floating label.invalid {
  color: var(--p-float-label-invalid-color);
}
</style>
