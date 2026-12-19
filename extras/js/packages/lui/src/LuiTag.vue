<script setup lang="ts">
import { X } from '@lucide/vue'
import type { Severity } from './types'
withDefaults(
  defineProps<{
    severity?: Severity
    value?: string | number
    rounded?: boolean
    removable?: boolean
  }>(),
  { severity: 'primary' },
)
defineEmits<{ remove: [] }>()
</script>

<template>
  <span
    class="lui-tag"
    :class="{ rounded }"
    :style="{
      background: 'var(--p-tag-' + severity + '-background)',
      color: 'var(--p-tag-' + severity + '-color)',
    }"
  >
    <slot name="icon" /><slot>{{ value }}</slot>
    <button
      v-if="removable"
      type="button"
      class="lui-action"
      :aria-label="'Remove ' + (value ?? '')"
      @click.stop="$emit('remove')"
    >
      <X size="1em" />
    </button>
  </span>
</template>
<style scoped>
.lui-tag {
  display: inline-flex;
  align-items: center;
  gap: var(--p-tag-gap);
  font-size: var(--p-tag-font-size);
  font-weight: var(--p-tag-font-weight);
  padding: 0.25rem 0.5rem;
  border-radius: var(--p-tag-border-radius);
}
.rounded {
  border-radius: var(--p-tag-rounded-border-radius);
}
</style>
