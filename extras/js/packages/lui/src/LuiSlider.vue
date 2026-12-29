<script setup lang="ts">
defineProps<{ min?: number; max?: number; step?: number; disabled?: boolean }>()
const value = defineModel<number>({ required: true })
</script>

<template>
  <input
    type="range"
    class="lui-slider"
    :min="min"
    :max="max"
    :step="step"
    :disabled="disabled"
    :value="value"
    @input="value = ($event.target as HTMLInputElement).valueAsNumber"
  />
</template>

<style scoped>
.lui-slider {
  min-width: 0;
  margin: 0;
  accent-color: var(--p-primary-color);
  cursor: pointer;
}
.lui-slider:disabled {
  cursor: default;
  opacity: var(--p-disabled-opacity);
}
</style>
