<script setup lang="ts">
import { Check, CircleX, Info, TriangleAlert, X } from '@lucide/vue'
import { shallowReactive, watchEffect } from 'vue'
import {
  ToastClose,
  ToastDescription,
  ToastProvider,
  ToastRoot,
  ToastTitle,
  ToastViewport,
} from 'reka-ui'
import { useServices, type ToastMessageOptions } from './services'

defineOptions({ inheritAttrs: false })
const { messages } = useServices()
// Keep each ToastRoot mounted until Reka finishes its exit animation.
const rendered = shallowReactive(new Map<number, ToastMessageOptions>())
watchEffect(() => {
  for (const [id, message] of messages) rendered.set(id, message)
})
// Reka pauses the entire viewport on focus. Each toast needs its own hover timer.
const timers = new Map<number, { timeout?: number; started: number; remaining: number }>()

function resume(id: number, life?: number): void {
  const remaining = timers.get(id)?.remaining ?? life
  if (remaining === undefined || !Number.isFinite(remaining) || remaining <= 0) return
  const timeout = window.setTimeout(() => messages.delete(id), remaining)
  timers.set(id, { timeout, started: performance.now(), remaining })
}

function pause(id: number): void {
  const timer = timers.get(id)
  if (timer?.timeout === undefined) return
  window.clearTimeout(timer.timeout)
  timer.timeout = undefined
  timer.remaining -= performance.now() - timer.started
  if (timer.remaining <= 0) messages.delete(id)
}

function clearTimer(id: number): void {
  window.clearTimeout(timers.get(id)?.timeout)
  timers.delete(id)
}

const icons = {
  success: Check,
  error: CircleX,
  warn: TriangleAlert,
  info: Info,
  secondary: Info,
  contrast: Info,
}
</script>
<template>
  <ToastProvider :duration="0">
    <Teleport to="body">
      <ToastViewport v-bind="$attrs" class="lui-toasts" label="Notifications ({hotkey})" />
    </Teleport>
    <ToastRoot
      v-for="[id, message] in rendered"
      :key="id"
      :open="messages.has(id)"
      as-child
      class="lui-toast"
      :data-severity="message.severity ?? 'info'"
      @vue:mounted="resume(id, message.life)"
      @vue:unmounted="clearTimer(id)"
      @pointerenter="pause(id)"
      @pointerleave="resume(id)"
      :style="{
        '--toast-color': 'var(--p-toast-' + (message.severity ?? 'info') + '-color)',
        '--toast-background': 'var(--p-toast-' + (message.severity ?? 'info') + '-background)',
        '--toast-border': 'var(--p-toast-' + (message.severity ?? 'info') + '-border-color)',
        '--toast-detail': 'var(--p-toast-' + (message.severity ?? 'info') + '-detail-color)',
        '--toast-shadow': 'var(--p-toast-' + (message.severity ?? 'info') + '-shadow)',
        '--toast-hover':
          'var(--p-toast-' + (message.severity ?? 'info') + '-close-button-hover-background)',
      }"
      @update:open="!$event && messages.delete(id)"
    >
      <li :inert="!messages.has(id)" @vue:unmounted="rendered.delete(id)">
        <slot name="message" :message="message">
          <component
            :is="icons[message.severity ?? 'info']"
            size="var(--p-toast-icon-size)"
            aria-hidden="true"
          />
          <div class="text">
            <ToastTitle v-if="message.summary">{{ message.summary }}</ToastTitle>
            <ToastDescription v-if="message.detail" class="detail">{{
              message.detail
            }}</ToastDescription>
            <button
              v-if="message.action"
              type="button"
              class="action"
              @click="message.action.onClick"
            >
              {{ message.action.label }}
            </button>
          </div>
        </slot>
        <ToastClose
          v-if="message.closable !== false"
          class="lui-action"
          aria-label="Dismiss notification"
        >
          <X size="var(--p-toast-close-icon-size)" />
        </ToastClose>
      </li>
    </ToastRoot>
  </ToastProvider>
</template>
<style scoped>
:global(.lui-toasts) {
  position: fixed;
  top: 20px;
  right: 20px;
  display: flex;
  flex-direction: column;
  gap: var(--p-toast-content-gap);
  width: min(var(--p-toast-width), calc(100vw - 40px));
  z-index: 1100;
  padding: 0;
  margin: 0;
  list-style: none;
}
:global(.lui-toast) {
  display: flex;
  align-items: flex-start;
  gap: var(--p-toast-content-gap);
  padding: var(--p-toast-content-padding);
  color: var(--toast-color);
  background: var(--toast-background);
  backdrop-filter: blur(var(--p-toast-blur));
  border: var(--p-toast-border-width) solid var(--toast-border);
  border-radius: var(--p-toast-border-radius);
  box-shadow: var(--toast-shadow);
  font-weight: var(--p-toast-summary-font-weight);
  font-size: var(--p-toast-summary-font-size);
}
.text {
  display: grid;
  min-width: 0;
  overflow-wrap: anywhere;
  gap: var(--p-toast-text-gap);
}
.action {
  justify-self: start;
  background: var(--p-transparent);
  border: none;
  padding: 0;
  cursor: pointer;
  color: inherit;
  text-decoration: underline;
}
.detail {
  color: var(--toast-detail);
  font-size: var(--p-toast-detail-font-size);
  font-weight: var(--p-toast-detail-font-weight);
}
.lui-action {
  flex: none;
  margin-inline-start: auto;
  width: var(--p-toast-close-button-width);
  height: var(--p-toast-close-button-height);
  border-radius: var(--p-toast-close-button-border-radius);
}
.lui-action:hover {
  background: var(--toast-hover);
}
@media (prefers-reduced-motion: no-preference) {
  :global(.lui-toast[data-state='open']) {
    animation: toast-in 300ms ease-out;
  }
  :global(.lui-toast[data-state='closed']) {
    pointer-events: none;
    animation: toast-out 250ms ease-in;
  }
}
@keyframes toast-in {
  from {
    opacity: 0;
    scale: 0.6;
  }
}
@keyframes toast-out {
  to {
    opacity: 0;
    scale: 0.6;
    translate: 0 -100%;
    margin-bottom: calc(-1 * (var(--reka-toast-height) + var(--p-toast-content-gap)));
  }
}
</style>
