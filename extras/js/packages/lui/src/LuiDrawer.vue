<script lang="ts">
import type { Component } from 'vue'
import LuiButton from './LuiButton.vue'

interface FooterButton {
  tooltip?: string | null
  props: InstanceType<typeof LuiButton>['$props'] & {
    form?: string
    onClick?: (event: MouseEvent) => void
  }
}

export interface FooterActions {
  leftButton?: FooterButton
  rightButton?: FooterButton
}
</script>
<script setup lang="ts">
import LuiDialog from './LuiDialog.vue'
import { vTooltip } from './tooltip'

withDefaults(
  defineProps<{
    title: string
    icon?: Component
    maxWidth?: string
    modal?: boolean
    flush?: boolean
    footerActions?: FooterActions
  }>(),
  { maxWidth: '420px' },
)
const visible = defineModel<boolean>('visible', { default: false })
</script>
<template>
  <LuiDialog
    v-model:visible="visible"
    class="lui-drawer"
    :style="{ maxWidth }"
    :modal="modal"
    :flush="flush"
  >
    <template #header>
      <slot name="header">
        <span class="drawer-title">
          <component
            :is="icon"
            v-if="icon"
            :size="20"
            color="var(--p-primary-color)"
            aria-hidden="true"
          />
          {{ title }}
        </span>
      </slot>
    </template>
    <slot />
    <template v-if="$slots.footer || footerActions" #footer>
      <slot name="footer">
        <LuiButton
          v-if="footerActions?.leftButton"
          class="left"
          v-bind="footerActions.leftButton.props"
          v-tooltip.top="footerActions.leftButton.tooltip"
        />
        <LuiButton
          v-if="footerActions?.rightButton"
          v-bind="footerActions.rightButton.props"
          v-tooltip.top="footerActions.rightButton.tooltip"
        />
      </slot>
    </template>
  </LuiDialog>
</template>
<style scoped>
:global(.lui-dialog.lui-drawer) {
  left: auto;
  right: min(1.5rem, 3vw);
  top: min(80px, 12dvh);
  height: max(calc(100dvh - 120px), 82dvh);
  width: 94vw;
  translate: none;
  color: var(--p-drawer-color);
  background: var(--p-drawer-background);
  border-color: var(--p-drawer-border-color);
  border-radius: var(--p-drawer-border-radius);
  box-shadow: var(--p-drawer-shadow);
  --p-dialog-header-padding: var(--p-drawer-header-padding);
}
.drawer-title {
  display: flex;
  align-items: center;
  gap: 8px;
  font-size: 16px;
  text-transform: uppercase;
}
.left {
  margin-right: auto;
}
@media (prefers-reduced-motion: no-preference) {
  :global(.lui-drawer[data-state='open']) {
    animation: slide-in 0.5s cubic-bezier(0.32, 0.72, 0, 1);
  }
  :global(.lui-drawer[data-state='closed']) {
    animation: slide-out 0.5s cubic-bezier(0.32, 0.72, 0, 1);
  }
}
@keyframes slide-in {
  from {
    transform: translateX(110%);
  }
}
@keyframes slide-out {
  to {
    transform: translateX(110%);
  }
}
</style>
