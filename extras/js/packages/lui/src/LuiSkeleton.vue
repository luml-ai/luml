<script setup lang="ts">
defineProps<{
  width?: string
  height?: string
  size?: string
  shape?: 'circle' | 'rectangle'
  borderRadius?: string
}>()
</script>

<template>
  <div
    aria-hidden="true"
    class="lui-skeleton"
    :style="{
      width: size ?? width ?? '100%',
      height: size ?? height ?? '1rem',
      borderRadius: shape === 'circle' ? '50%' : borderRadius,
    }"
  />
</template>
<style scoped>
.lui-skeleton {
  background: var(--p-skeleton-background);
  border-radius: var(--p-skeleton-border-radius);
}
@media (prefers-reduced-motion: no-preference) {
  .lui-skeleton {
    animation: pulse 1s ease-in-out infinite alternate;
  }
}
@keyframes pulse {
  to {
    opacity: 0.5;
  }
}
</style>
