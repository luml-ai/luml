<script setup lang="ts">
import { SwitchRoot, SwitchThumb } from 'reka-ui'
defineProps<{ disabled?: boolean }>()
const model = defineModel<boolean>({ default: false })
</script>
<template>
  <SwitchRoot v-model="model" :disabled="disabled" class="lui-choice lui-switch">
    <SwitchThumb class="thumb" />
  </SwitchRoot>
</template>
<style scoped>
.lui-switch {
  justify-items: start;
  width: var(--p-toggleswitch-width);
  height: var(--p-toggleswitch-height);
  background: var(--p-toggleswitch-background);
  border: 0;
  border-radius: var(--p-toggleswitch-border-radius);
  padding: 0 var(--p-toggleswitch-gap);
}
.thumb {
  position: relative;
  inset-inline-start: 0;
  width: var(--p-toggleswitch-handle-size);
  height: var(--p-toggleswitch-handle-size);
  border-radius: var(--p-toggleswitch-handle-border-radius);
  background: var(--p-toggleswitch-handle-background);
  box-shadow: var(--p-toggleswitch-shadow);
}
.lui-switch:hover {
  background: var(--p-toggleswitch-hover-background);
}
.lui-switch[data-state='checked'] {
  background: var(--p-toggleswitch-checked-background);
}
.lui-switch[data-state='checked'] .thumb {
  inset-inline-start: calc(100% - var(--p-toggleswitch-handle-size));
}
@media (prefers-reduced-motion: no-preference) {
  .thumb {
    transition: inset-inline-start var(--p-transition-duration);
  }
}
</style>
