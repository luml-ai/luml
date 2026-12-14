<script lang="ts">
export interface TreeNode<T = unknown> {
  key: string
  label: string
  data?: T
  children?: TreeNode<T>[]
  disabled?: boolean
}
</script>
<script setup lang="ts" generic="T = unknown">
import { ChevronRight } from '@lucide/vue'
import { TreeItem, TreeRoot, TreeVirtualizer } from 'reka-ui'

const props = withDefaults(
  defineProps<{
    items: TreeNode<T>[]
    itemSize?: number
    selectBranches?: boolean
  }>(),
  { itemSize: 40 },
)
const selected = defineModel<TreeNode<T> | null>()
const expanded = defineModel<string[]>('expanded', { default: () => [] })
defineSlots<{
  default?(props: { node: TreeNode<T>; expanded: boolean; selected: boolean }): unknown
}>()

function onSelect(
  event: CustomEvent<{ originalEvent: Event }>,
  key: string,
  branch: boolean,
): void {
  if (!branch || props.selectBranches) return
  event.preventDefault()
  // Reka toggles on click, but Enter and Space only dispatch a selection event.
  if (event.detail.originalEvent instanceof KeyboardEvent) {
    expanded.value = expanded.value.includes(key)
      ? expanded.value.filter((value) => value !== key)
      : [...expanded.value, key]
  }
}
</script>
<template>
  <TreeRoot
    v-model:expanded="expanded"
    as="div"
    class="lui-tree"
    :items="items"
    :get-key="(node) => node.key"
    :model-value="selected ?? undefined"
    selection-behavior="replace"
    @update:model-value="selected = $event"
  >
    <TreeVirtualizer
      :key="itemSize"
      v-slot="{ item }"
      :estimate-size="itemSize"
      :text-content="(node) => node.label"
    >
      <TreeItem
        v-slot="{ isExpanded, isSelected }"
        v-bind="item.bind"
        as="div"
        class="lui-tree-node"
        :disabled="item.value.disabled"
        :style="{ height: itemSize + 'px', '--level': item.level }"
        @select="onSelect($event, item.value.key, item.hasChildren)"
      >
        <ChevronRight
          v-if="item.hasChildren"
          :size="14"
          class="chevron"
          :class="{ expanded: isExpanded }"
          aria-hidden="true"
        />
        <slot :node="item.value as TreeNode<T>" :expanded="isExpanded" :selected="isSelected">
          {{ item.value.label }}
        </slot>
      </TreeItem>
    </TreeVirtualizer>
  </TreeRoot>
</template>
<style scoped>
.lui-tree {
  height: 100%;
  overflow: auto;
  box-sizing: border-box;
  padding: var(--p-tree-padding);
  color: var(--p-tree-color);
  background: var(--p-tree-background);
}
.lui-tree-node {
  display: flex;
  align-items: center;
  box-sizing: border-box;
  width: max-content;
  min-width: 100%;
  gap: 8px;
  padding-inline: calc(10px + (var(--level) - 1) * var(--p-tree-indent)) 10px;
  white-space: nowrap;
  cursor: pointer;
  border-radius: var(--p-tree-node-border-radius);
}
.lui-tree-node:hover:where(:not([aria-disabled])) {
  color: var(--p-tree-node-hover-color);
  background: var(--p-tree-node-hover-background);
}
.lui-tree-node[aria-selected='true'] {
  color: var(--p-tree-node-selected-color);
  background: var(--p-tree-node-selected-background);
}
.lui-tree-node:focus-visible {
  outline: var(--p-tree-node-focus-ring-width) solid var(--p-tree-node-focus-ring-color);
  outline-offset: var(--p-tree-node-focus-ring-offset);
}
.lui-tree-node[aria-disabled] {
  opacity: var(--p-disabled-opacity);
  cursor: default;
}
.chevron {
  color: var(--p-tree-node-toggle-button-color);
}
.expanded {
  transform: rotate(90deg);
}
</style>
