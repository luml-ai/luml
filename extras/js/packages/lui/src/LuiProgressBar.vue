<script setup lang="ts">
import { computed } from 'vue'
import { ProgressRoot, ProgressIndicator } from 'reka-ui'
const props = withDefaults(defineProps<{ value?: number | null; showValue?: boolean }>(), {
  showValue: true,
})
const percent = computed(() =>
  props.value == null || !Number.isFinite(props.value)
    ? null
    : Math.max(0, Math.min(100, props.value)),
)
</script>

<template>
  <ProgressRoot class="lui-progress" :model-value="percent">
    <ProgressIndicator class="fill" :style="{ width: percent === null ? '40%' : percent + '%' }">
      <slot v-if="percent !== null && showValue" :value="percent">{{ percent }}%</slot>
    </ProgressIndicator>
  </ProgressRoot>
</template>
<style scoped>
.lui-progress {
  width: 100%;
  background: var(--p-progressbar-background);
  border-radius: var(--p-progressbar-border-radius);
  height: var(--p-progressbar-height);
  overflow: hidden;
}
.fill {
  height: 100%;
  display: grid;
  place-items: center;
  background: var(--p-progressbar-value-background);
  color: var(--p-progressbar-label-color);
  font-size: var(--p-progressbar-font-size);
  font-weight: var(--p-progressbar-label-font-weight);
}
@media (prefers-reduced-motion: no-preference) {
  .fill[data-state='indeterminate'] {
    animation: loading 1.4s linear infinite;
  }
}
@keyframes loading {
  from {
    transform: translateX(-100%);
  }
  to {
    transform: translateX(250%);
  }
}
</style>
