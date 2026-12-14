<script lang="ts">
export interface VirtualListRange {
  first: number
  last: number
}
</script>
<script setup lang="ts" generic="T">
import { computed, ref, watch } from 'vue'
import { useVirtualizer } from '@tanstack/vue-virtual'

const props = defineProps<{
  items: readonly T[]
  itemSize: number
  itemKey?: (item: T, index: number) => string | number
  overscan?: number
  lazy?: boolean
}>()
const emit = defineEmits<{ lazyLoad: [range: VirtualListRange] }>()
defineSlots<{
  item(props: { item: T; index: number }): unknown
  empty?(): unknown
}>()

const viewport = ref<HTMLDivElement>()
const virtualizer = useVirtualizer(
  computed(() => ({
    count: props.items.length,
    getScrollElement: () => viewport.value ?? null,
    estimateSize: () => props.itemSize,
    overscan: props.overscan ?? 3,
  })),
)
watch(
  () => props.itemSize,
  () => virtualizer.value.measure(),
)
const rows = computed(() => virtualizer.value.getVirtualItems())
const first = computed(() => rows.value[0]?.index ?? 0)
const last = computed(() => (rows.value.at(-1)?.index ?? -1) + 1)
watch([first, last, () => props.lazy], ([first, last, lazy]) => {
  if (lazy && last > first) emit('lazyLoad', { first, last })
})
</script>
<template>
  <div ref="viewport" class="lui-virtual-list" role="list" tabindex="0">
    <div v-if="items.length" class="content" :style="{ height: virtualizer.getTotalSize() + 'px' }">
      <div
        v-for="row in rows"
        :key="itemKey?.(items[row.index], row.index) ?? row.index"
        role="listitem"
        :aria-setsize="items.length"
        :aria-posinset="row.index + 1"
        class="item"
        :style="{ height: row.size + 'px', transform: 'translateY(' + row.start + 'px)' }"
      >
        <slot name="item" :item="items[row.index]" :index="row.index" />
      </div>
    </div>
    <slot v-else name="empty" />
  </div>
</template>
<style scoped>
.lui-virtual-list {
  overflow: auto;
  height: 100%;
  overflow-anchor: none;
}
.content {
  position: relative;
}
.item {
  position: absolute;
  inset: 0 0 auto;
}
</style>
