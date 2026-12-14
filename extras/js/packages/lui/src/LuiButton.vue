<script setup lang="ts">
import { computed } from 'vue'
import { LoaderCircle } from '@lucide/vue'
import type { Severity } from './types'

const props = withDefaults(
  defineProps<{
    label?: string
    type?: 'button' | 'submit' | 'reset'
    href?: string
    severity?: Severity | 'help'
    variant?: 'outlined' | 'text' | 'link'
    size?: 'small' | 'large'
    disabled?: boolean
    loading?: boolean
    rounded?: boolean
    fluid?: boolean
  }>(),
  { severity: 'primary', type: 'button' },
)

const blocked = computed(() => props.disabled || props.loading)
const token = computed(() => {
  if (props.variant === 'link') return '--p-button-link'
  return '--p-button-' + (props.variant ? props.variant + '-' : '') + props.severity
})
</script>

<template>
  <component
    :is="href ? 'a' : 'button'"
    class="lui-button"
    :class="[size, variant, { rounded, fluid, icon: !label && !$slots.default }]"
    :type="href ? undefined : type"
    :href="blocked ? undefined : href"
    :draggable="href ? false : undefined"
    :disabled="!href && blocked"
    :aria-disabled="blocked || undefined"
    :aria-busy="loading || undefined"
    :style="{
      '--bg': 'var(' + token + '-background, transparent)',
      '--fg': 'var(' + token + '-color)',
      '--border': 'var(' + token + '-border-color, transparent)',
      '--hover-border': 'var(' + token + '-hover-border-color, var(--border))',
      '--active-border': 'var(' + token + '-active-border-color, var(--border))',
      '--hover': 'var(' + token + '-hover-background, transparent)',
      '--hover-fg': 'var(' + token + '-hover-color, var(--fg))',
      '--active': 'var(' + token + '-active-background, transparent)',
      '--active-fg': 'var(' + token + '-active-color, var(--fg))',
    }"
    @click.capture="blocked && $event.stopImmediatePropagation()"
  >
    <LoaderCircle v-if="loading" class="lui-spin" size="1em" aria-hidden="true" />
    <slot v-else name="icon" />
    <slot>{{ label }}</slot>
  </component>
</template>

<style scoped>
.lui-button {
  display: inline-flex;
  box-sizing: border-box;
  justify-content: center;
  align-items: center;
  gap: var(--p-button-gap);
  font: inherit;
  font-weight: var(--p-button-label-font-weight);
  text-decoration: none;
  padding: var(--p-button-padding-y) var(--p-button-padding-x);
  color: var(--fg);
  background: var(--bg);
  border: 1px solid var(--border);
  border-radius: var(--p-button-border-radius);
  cursor: pointer;
}
.lui-button:not(:has(.lui-badge)) {
  overflow: hidden;
}
.small {
  font-size: var(--p-button-sm-font-size);
  padding: var(--p-button-sm-padding-y) var(--p-button-sm-padding-x);
}
.large {
  font-size: var(--p-button-lg-font-size);
  padding: var(--p-button-lg-padding-y) var(--p-button-lg-padding-x);
}
.icon {
  width: var(--p-button-icon-only-width);
  aspect-ratio: 1;
  padding: 0;
}
.rounded {
  border-radius: var(--p-button-rounded-border-radius);
}
.fluid {
  width: 100%;
}
[aria-disabled] {
  opacity: var(--p-disabled-opacity);
  cursor: default;
}
.lui-button:not([aria-disabled]):hover {
  background: var(--hover);
  border-color: var(--hover-border);
  color: var(--hover-fg);
}
.link:hover {
  text-decoration: underline;
}
.lui-button:not([aria-disabled]):active {
  background: var(--active);
  border-color: var(--active-border);
  color: var(--active-fg);
}
.lui-button:focus-visible {
  outline: var(--p-focus-ring-width) solid var(--p-focus-ring-color);
  outline-offset: var(--p-focus-ring-offset);
}
</style>
