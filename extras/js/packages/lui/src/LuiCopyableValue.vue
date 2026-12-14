<script setup lang="ts">
import { onBeforeUnmount, ref } from 'vue'
import { Check, Copy } from '@lucide/vue'
import LuiButton from './LuiButton.vue'
import { useToast } from './services'
import { shorten } from './shorten'
import { vTooltip } from './tooltip'

const props = withDefaults(
  defineProps<{
    value: string
    label?: string
    copiedLabel?: string
    writeText?: (text: string) => Promise<void>
    variant?: 'text' | 'button' | 'icon' | 'block' | 'outlined'
    truncate?: number
    iconSize?: number
  }>(),
  { label: 'Copy', copiedLabel: 'Copied', variant: 'text' },
)

const toast = useToast()
const copied = ref(false)
let timer: number | undefined
onBeforeUnmount(() => window.clearTimeout(timer))

async function copy(): Promise<void> {
  try {
    if (props.writeText) await props.writeText(props.value)
    else await navigator.clipboard.writeText(props.value)
    copied.value = true
    window.clearTimeout(timer)
    timer = window.setTimeout(() => {
      copied.value = false
    }, 2000)
  } catch {
    copied.value = false
    toast.add({
      severity: 'error',
      summary: 'Error',
      detail: 'Failed to copy to clipboard',
      life: 3000,
    })
  }
}
</script>
<template>
  <span class="lui-copyable" :class="variant">
    <pre v-if="variant === 'block'">{{ value }}</pre>
    <span v-else-if="variant === 'text' || variant === 'button'">{{
      truncate ? shorten(value, truncate) : value
    }}</span>
    <LuiButton
      v-tooltip.top="copied ? copiedLabel : label"
      severity="secondary"
      :aria-label="copied ? copiedLabel : label"
      :rounded="variant === 'block'"
      :variant="variant === 'outlined' ? 'outlined' : 'text'"
      size="small"
      @click.prevent.stop="copy"
      @mousedown.stop
      @pointerdown.stop
    >
      <span v-if="variant === 'outlined'">{{ label }}</span>
      <component
        :is="copied ? Check : Copy"
        :size="iconSize ?? (variant === 'block' ? 14 : 12)"
        aria-hidden="true"
      />
    </LuiButton>
  </span>
</template>
<style scoped>
.lui-copyable {
  display: inline-flex;
  align-items: center;
  gap: 4px;
  flex: none;
  font-size: 12px;
}
.button {
  padding: 4px 8px;
  border-radius: var(--p-border-radius-lg);
  background: var(--p-card-background);
}
.lui-copyable:not(.outlined) button {
  width: 20px;
  height: 20px;
  padding: 0;
}
.block {
  display: block;
  position: relative;
  border: 1px solid var(--p-surface-200);
  border-radius: var(--p-border-radius-lg);
  background: var(--p-surface-50);
}
[data-theme='dark'] .block {
  border-color: var(--p-surface-700);
  background: var(--p-surface-800);
}
.block pre {
  margin: 0;
  max-height: 24rem;
  padding: 0.75rem 2.5rem 0.75rem 0.75rem;
  font-size: 0.875rem;
  line-height: 1.625;
  overflow: auto;
  white-space: pre-wrap;
  user-select: all;
}
.block button {
  position: absolute;
  right: 4px;
  top: 4px;
}
</style>
