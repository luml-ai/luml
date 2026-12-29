<script setup lang="ts">
import { computed } from 'vue'
import { ChevronLeft, ChevronRight, ChevronsLeft, ChevronsRight } from '@lucide/vue'
import {
  PaginationFirst,
  PaginationLast,
  PaginationList,
  PaginationListItem,
  PaginationNext,
  PaginationPrev,
  PaginationRoot,
} from 'reka-ui'
import type { PageState } from './navigation'

const props = withDefaults(
  defineProps<{
    rows: number
    totalRecords: number
    alwaysShow?: boolean
    disabled?: boolean
  }>(),
  { alwaysShow: true },
)
const first = defineModel<number>('first', { default: 0 })
const emit = defineEmits<{ page: [event: PageState] }>()
const pageSize = computed(() => Math.max(1, props.rows))
const page = computed(() => Math.floor(first.value / pageSize.value) + 1)

function changePage(value: number): void {
  const rows = pageSize.value
  const offset = (value - 1) * rows
  if (offset === first.value) return
  first.value = offset
  emit('page', {
    first: offset,
    rows,
    page: value - 1,
    pageCount: Math.ceil(props.totalRecords / rows),
  })
}
</script>

<template>
  <PaginationRoot
    v-show="alwaysShow || totalRecords > pageSize"
    class="lui-paginator"
    :page="page"
    :items-per-page="pageSize"
    :total="totalRecords"
    :disabled="disabled"
    clamp-page
    @update:page="changePage"
  >
    <PaginationList v-slot="{ items }" class="list">
      <PaginationFirst
        ><ChevronsLeft size="var(--p-icon-size)" aria-hidden="true"
      /></PaginationFirst>
      <PaginationPrev><ChevronLeft size="var(--p-icon-size)" aria-hidden="true" /></PaginationPrev>
      <template v-for="item in items" :key="item.type === 'page' ? item.value : item.type">
        <PaginationListItem v-if="item.type === 'page'" :value="item.value" />
      </template>
      <PaginationNext><ChevronRight size="var(--p-icon-size)" aria-hidden="true" /></PaginationNext>
      <PaginationLast
        ><ChevronsRight size="var(--p-icon-size)" aria-hidden="true"
      /></PaginationLast>
    </PaginationList>
  </PaginationRoot>
</template>

<style scoped>
.lui-paginator {
  background: var(--p-paginator-background);
  color: var(--p-paginator-color);
  padding: 0.5rem 1rem;
  border-radius: var(--p-paginator-border-radius);
}
.list {
  display: flex;
  flex-wrap: wrap;
  justify-content: center;
  gap: var(--p-paginator-gap);
}
.list :deep(button) {
  display: grid;
  place-items: center;
  min-width: var(--p-paginator-nav-button-width);
  height: var(--p-paginator-nav-button-height);
  background: var(--p-paginator-nav-button-background);
  color: var(--p-paginator-nav-button-color);
  border: none;
  border-radius: var(--p-paginator-nav-button-border-radius);
  font: inherit;
  cursor: pointer;
}
.list :deep(button:disabled) {
  opacity: var(--p-disabled-opacity);
  cursor: default;
}
.list :deep(button:enabled:hover) {
  background: var(--p-paginator-nav-button-hover-background);
  color: var(--p-paginator-nav-button-hover-color);
}
.list :deep(button[aria-current]) {
  background: var(--p-paginator-nav-button-selected-background);
  color: var(--p-paginator-nav-button-selected-color);
}
.list :deep(button:focus-visible) {
  outline: var(--p-paginator-nav-button-focus-ring-width) solid
    var(--p-paginator-nav-button-focus-ring-color);
  outline-offset: var(--p-paginator-nav-button-focus-ring-offset);
}
</style>
