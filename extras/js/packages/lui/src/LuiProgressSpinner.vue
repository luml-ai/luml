<script setup lang="ts">
withDefaults(defineProps<{ strokeWidth?: number | string }>(), { strokeWidth: 2 })
</script>
<template>
  <svg
    role="progressbar"
    aria-label="Loading"
    class="lui-spin"
    viewBox="0 0 48 48"
    width="100"
    height="100"
  >
    <circle
      cx="24"
      cy="24"
      r="20"
      fill="none"
      stroke="var(--p-progressspinner-color-2)"
      :stroke-width="strokeWidth"
      stroke-linecap="round"
      stroke-dasharray="90 126"
    />
  </svg>
</template>
