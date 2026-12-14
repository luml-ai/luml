<script setup lang="ts" generic="T extends Choice & { value: string }">
import { ChevronDown } from '@lucide/vue'
import {
  AccordionContent,
  AccordionHeader,
  AccordionItem,
  AccordionRoot,
  AccordionTrigger,
} from 'reka-ui'
import type { Choice } from './types'

defineProps<{ items: T[]; multiple?: boolean; lazy?: boolean }>()
const model = defineModel<string | string[]>()
</script>

<template>
  <AccordionRoot
    v-model="model"
    class="lui-accordion"
    :type="multiple ? 'multiple' : 'single'"
    :unmount-on-hide="lazy"
    collapsible
  >
    <AccordionItem
      v-for="item in items"
      :key="item.value"
      class="item"
      :value="item.value"
      :disabled="item.disabled"
    >
      <AccordionHeader class="heading">
        <AccordionTrigger class="trigger">
          <slot name="header" :item="item">{{ item.label }}</slot>
          <ChevronDown class="chevron" size="var(--p-icon-size)" aria-hidden="true" />
        </AccordionTrigger>
      </AccordionHeader>
      <AccordionContent class="content">
        <div class="body"><slot :item="item" /></div>
      </AccordionContent>
    </AccordionItem>
  </AccordionRoot>
</template>

<style scoped>
.item {
  border-bottom: var(--p-accordion-panel-border-width) solid var(--p-accordion-panel-border-color);
}
.heading {
  margin: 0;
  font: inherit;
}
.trigger {
  display: flex;
  align-items: center;
  justify-content: space-between;
  width: 100%;
  border: none;
  padding: var(--p-accordion-header-padding);
  font: inherit;
  font-weight: var(--p-accordion-header-font-weight);
  color: var(--p-accordion-header-color);
  background: var(--p-accordion-header-background);
  cursor: pointer;
}
.trigger:hover:not(:disabled) {
  color: var(--p-accordion-header-hover-color);
  background: var(--p-accordion-header-hover-background);
}
.trigger[data-state='open'] {
  color: var(--p-accordion-header-active-color);
  background: var(--p-accordion-header-active-background);
}
.trigger[data-state='open'] .chevron {
  transform: rotate(180deg);
}
.trigger:disabled {
  opacity: var(--p-disabled-opacity);
  cursor: default;
}
.trigger:focus-visible {
  outline: var(--p-accordion-header-focus-ring-width) solid
    var(--p-accordion-header-focus-ring-color);
  outline-offset: var(--p-accordion-header-focus-ring-offset);
}
.body {
  background: var(--p-accordion-content-background);
  color: var(--p-accordion-content-color);
  padding: 0 var(--p-accordion-header-padding) var(--p-accordion-header-padding);
}
@media (prefers-reduced-motion: no-preference) {
  .chevron {
    transition: transform 200ms ease-out;
  }
  .content[data-state='open'] {
    animation: expand 200ms ease-out;
  }
  .content[data-state='closed']:not([hidden]) {
    animation: collapse 200ms ease-out;
  }
}
@keyframes expand {
  from {
    overflow: clip;
    height: 0;
  }
  to {
    overflow: clip;
    height: var(--reka-accordion-content-height);
  }
}
@keyframes collapse {
  from {
    overflow: clip;
    height: var(--reka-accordion-content-height);
  }
  to {
    overflow: clip;
    height: 0;
  }
}
</style>
