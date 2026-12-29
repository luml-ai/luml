<template>
  <LuiTree
    v-slot="{ node }"
    aria-label="Attachments"
    class="file-tree"
    :items="items"
    :model-value="selection"
    :item-size="41"
    @update:model-value="onSelect"
  >
    <component :is="fileIcon(node)" :size="14" aria-hidden="true" />
    <span class="node-name">{{ node.label }}</span>
  </LuiTree>
</template>

<script setup lang="ts">
import { computed, type Component } from 'vue'
import { LuiTree, type TreeNode } from '@luml/lui'
import { Folder, File, FileText, FileMusic, FileVideo, FileImage, FileCode } from '@lucide/vue'
import { getFileType, type FileType } from '../utils/fileTypes'
import type { FileNode, FileNodeEmits } from '../interfaces/interfaces'

const FILE_TYPE_ICONS: Record<FileType, Component> = {
  image: FileImage,
  svg: FileImage,
  audio: FileMusic,
  video: FileVideo,
  pdf: FileText,
  text: FileText,
  table: FileText,
  code: FileCode,
  html: FileCode,
}

const props = defineProps<{
  tree: FileNode[]
  selected: FileNode | null
}>()

const emit = defineEmits<FileNodeEmits>()
const items = computed(() => treeItems(props.tree))
const selection = computed(() =>
  props.selected?.path ? { key: 'file:' + props.selected.path, label: props.selected.name } : null,
)

function treeItems(files: FileNode[], parent = ''): TreeNode<FileNode>[] {
  return files.map((file) => {
    const path = parent + '/' + file.name
    return {
      key: file.type === 'file' && file.path ? 'file:' + file.path : 'node:' + path,
      label: file.name,
      data: file,
      children: file.type === 'folder' ? treeItems(file.children ?? [], path) : undefined,
    }
  })
}

function fileIcon(node: TreeNode<FileNode>): Component {
  if (node.children) return Folder
  const type = getFileType(node.label)
  return type ? FILE_TYPE_ICONS[type] : File
}

function onSelect(node: TreeNode<FileNode> | null | undefined): void {
  if (node?.data?.type === 'file') emit('select', node.data)
}
</script>

<style scoped>
.file-tree {
  width: 250px;
  --p-tree-padding: 8px;
  --p-tree-indent: 21px;
  --p-tree-node-border-radius: 8px;
  --p-tree-node-selected-background: var(--p-menu-item-focus-background);
  --p-tree-node-selected-color: var(--p-tree-color);
  border-right: 1px solid var(--p-divider-border-color);
}
</style>
