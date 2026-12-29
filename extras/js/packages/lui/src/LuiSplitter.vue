<script setup lang="ts">
import { SplitterGroup, SplitterPanel, SplitterResizeHandle } from 'reka-ui'

withDefaults(
  defineProps<{
    direction?: 'horizontal' | 'vertical'
    defaultSize?: number
    minSize?: number
    maxSize?: number
    handleLabel?: string
  }>(),
  {
    direction: 'horizontal',
    defaultSize: 50,
    minSize: 10,
    maxSize: 90,
    handleLabel: 'Resize panels',
  },
)
defineEmits<{ resize: [size: number] }>()
defineSlots<{
  first(): unknown
  second(): unknown
}>()
</script>
<template>
  <SplitterGroup class="lui-splitter" :direction="direction">
    <SplitterPanel
      :default-size="defaultSize"
      :min-size="minSize"
      :max-size="maxSize"
      @resize="$emit('resize', $event)"
    >
      <slot name="first" />
    </SplitterPanel>
    <SplitterResizeHandle class="handle" :aria-label="handleLabel" />
    <SplitterPanel :min-size="100 - maxSize">
      <slot name="second" />
    </SplitterPanel>
  </SplitterGroup>
</template>
<style scoped>
.lui-splitter {
  box-sizing: border-box;
  color: var(--p-splitter-color);
  background: var(--p-splitter-background);
  border: 1px solid var(--p-splitter-border-color);
}
.handle {
  flex: 0 0 6px;
  display: grid;
  place-items: center;
  background: var(--p-splitter-gutter-background);
}
.handle::after {
  content: '';
  width: 2px;
  height: var(--p-splitter-handle-size);
  border-radius: var(--p-splitter-handle-border-radius);
  background: var(--p-splitter-color);
  opacity: 0.5;
}
.handle[aria-orientation='horizontal']::after {
  width: var(--p-splitter-handle-size);
  height: 2px;
}
.handle:hover,
.handle:focus-visible,
.handle[data-state='drag'] {
  background: var(--p-splitter-handle-focus-ring-color);
}
.handle:focus-visible {
  outline: var(--p-splitter-handle-focus-ring-width) solid var(--p-splitter-handle-focus-ring-color);
  outline-offset: var(--p-splitter-handle-focus-ring-offset);
}
</style>
