<script setup lang="ts" generic="T extends BreadcrumbItem">
import { ChevronRight } from '@lucide/vue'
import type { BreadcrumbItem } from './navigation'

defineProps<{ items: T[] }>()
</script>

<template>
  <nav class="lui-breadcrumb" aria-label="Breadcrumb">
    <ol>
      <li
        v-for="(item, index) in items"
        :key="index"
        :aria-current="index === items.length - 1 ? 'page' : undefined"
      >
        <ChevronRight v-if="index" class="separator" aria-hidden="true" size="var(--p-icon-size)" />
        <span>
          <slot name="item" :item="item">
            <a v-if="item.href" :href="item.href">{{ item.label }}</a>
            <template v-else>{{ item.label }}</template>
          </slot>
        </span>
      </li>
    </ol>
  </nav>
</template>

<style scoped>
.lui-breadcrumb {
  padding: var(--p-breadcrumb-padding);
  color: var(--p-breadcrumb-item-color);
  background: var(--p-breadcrumb-background);
}
ol,
li {
  display: flex;
  align-items: center;
  gap: var(--p-breadcrumb-gap);
}
ol {
  flex-wrap: wrap;
  margin: 0;
  padding: 0;
  list-style: none;
}
li {
  overflow-wrap: anywhere;
}
.separator {
  flex: none;
  color: var(--p-breadcrumb-separator-color);
}
li :deep(a) {
  color: inherit;
  text-decoration: none;
  border-radius: var(--p-breadcrumb-item-border-radius);
}
li :deep(a:hover) {
  color: var(--p-breadcrumb-item-hover-color);
}
li :deep(a:focus-visible) {
  outline: var(--p-breadcrumb-item-focus-ring-width) solid var(--p-breadcrumb-item-focus-ring-color);
  outline-offset: var(--p-breadcrumb-item-focus-ring-offset);
}
</style>
