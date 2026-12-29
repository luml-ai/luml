<script setup lang="ts">
import type { Severity } from './types'
withDefaults(defineProps<{ value?: string | number; severity?: Severity }>(), {
  severity: 'primary',
})
</script>

<template>
  <span class="lui-badge" :class="{ overlay: $slots.default }">
    <slot />
    <span
      :class="{ dot: value == null }"
      :style="{
        background: 'var(--p-badge-' + severity + '-background)',
        color: 'var(--p-badge-' + severity + '-color)',
      }"
      >{{ value }}</span
    >
  </span>
</template>

<style scoped>
.lui-badge {
  position: relative;
  display: inline-flex;
}
.lui-badge > span:last-child {
  display: inline-grid;
  place-items: center;
  box-sizing: border-box;
  font-size: var(--p-badge-font-size);
  font-weight: var(--p-badge-font-weight);
  min-width: var(--p-badge-min-width);
  height: var(--p-badge-height);
  padding: 0 0.4em;
  border-radius: var(--p-badge-height);
}
.overlay > span:last-child {
  position: absolute;
  top: 0;
  right: 0;
  transform: translate(50%, -50%);
}
.lui-badge > span.dot:last-child {
  min-width: var(--p-badge-dot-size);
  height: var(--p-badge-dot-size);
  padding: 0;
}
</style>
