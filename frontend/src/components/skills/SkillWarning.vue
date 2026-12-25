<template>
  <div class="message" role="status">
    <TriangleAlert :size="16" class="message-icon" />
    <div class="message-content">
      <h3 class="message-title">{{ title }}</h3>
      <p class="message-description">{{ description }}</p>
    </div>
  </div>
</template>

<script setup lang="ts">
import { TriangleAlert } from '@lucide/vue'

defineProps<{ title: string; description: string }>()
</script>

<style scoped>
/* As StageWarning. */
.message {
  padding: var(--p-toast-content-padding);
  background-color: var(--p-toast-warn-background);
  border-radius: var(--p-toast-border-radius);
  border: var(--p-toast-border-width) solid var(--p-toast-warn-border-color);
  color: var(--p-toast-warn-color);
  display: flex;
  gap: var(--p-toast-content-gap);
}
.message-icon {
  flex: 0 0 auto;
}
.message-content {
  flex: 1 1 auto;
  display: flex;
  flex-direction: column;
  gap: var(--p-toast-text-gap);
}
.message-title {
  font-weight: var(--p-toast-summary-font-weight);
  font-size: var(--p-toast-summary-font-size);
}
.message-description {
  font-weight: var(--p-toast-detail-font-weight);
  font-size: var(--p-toast-detail-font-size);
  color: var(--p-toast-warn-detail-color);
}
</style>
