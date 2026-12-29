<script setup lang="ts">
import LuiMessage from './LuiMessage.vue'

defineOptions({ inheritAttrs: false })
defineProps<{ message?: string | null; spaced?: boolean }>()
</script>

<template>
  <Transition name="error">
    <div v-if="message" class="field-error" :class="{ spaced }">
      <LuiMessage v-bind="$attrs" variant="simple" size="small" severity="error">
        {{ message }}
      </LuiMessage>
    </div>
  </Transition>
</template>

<style scoped>
.field-error {
  display: grid;
  grid-template-rows: 1fr;
}
.lui-message {
  min-height: 0;
  overflow: hidden;
  overflow-wrap: anywhere;
}
@media (prefers-reduced-motion: no-preference) {
  .error-enter-active,
  .error-leave-active {
    transition-property: grid-template-rows, opacity, margin-top;
    transition-duration: var(--p-transition-duration);
  }
  .error-enter-from,
  .error-leave-to {
    grid-template-rows: 0fr;
    opacity: 0;
  }
  .spaced.error-enter-from,
  .spaced.error-leave-to {
    margin-top: calc(-1 * var(--p-message-content-gap));
  }
}
</style>
