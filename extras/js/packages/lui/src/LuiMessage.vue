<script setup lang="ts">
import { ref } from 'vue'
import { X } from '@lucide/vue'
withDefaults(
  defineProps<{
    severity?: 'info' | 'success' | 'warn' | 'error' | 'secondary' | 'contrast'
    variant?: 'simple' | 'outlined'
    size?: 'small' | 'large'
    closable?: boolean
  }>(),
  { severity: 'info' },
)
defineEmits<{ close: [] }>()
const visible = ref(true)
</script>

<template>
  <div
    v-if="visible"
    role="alert"
    class="lui-message"
    :class="[size, variant]"
    :style="{
      '--message-color': 'var(--p-message-' + severity + '-color)',
      '--message-bg': 'var(--p-message-' + severity + '-background)',
      '--message-border': 'var(--p-message-' + severity + '-border-color)',
      '--message-shadow': 'var(--p-message-' + severity + '-shadow)',
    }"
  >
    <slot name="icon" /><slot />
    <button
      v-if="closable"
      type="button"
      aria-label="Close"
      class="lui-action"
      @click="
        () => {
          visible = false
          $emit('close')
        }
      "
    >
      <X size="1em" />
    </button>
  </div>
</template>

<style scoped>
.lui-message {
  display: flex;
  align-items: center;
  gap: var(--p-message-content-gap);
  font-size: var(--p-message-text-font-size);
  font-weight: var(--p-message-text-font-weight);
  color: var(--message-color);
  background: var(--message-bg);
  padding: 0.75rem 1rem;
  border: var(--p-message-border-width) solid var(--message-border);
  border-radius: var(--p-message-border-radius);
  box-shadow: var(--message-shadow);
}
.small {
  font-size: var(--p-message-text-sm-font-size);
}
.large {
  font-size: var(--p-message-text-lg-font-size);
}
.outlined {
  background: var(--p-transparent);
  border-color: currentColor;
  box-shadow: none;
}
.simple {
  background: var(--p-transparent);
  border: 0;
  box-shadow: none;
  padding: 0;
}
button {
  margin-inline-start: auto;
  width: var(--p-message-close-button-width);
  height: var(--p-message-close-button-height);
}
</style>
