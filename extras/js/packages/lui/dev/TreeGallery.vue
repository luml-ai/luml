<script setup lang="ts">
import { ref } from 'vue'
import { FileText, Folder } from '@lucide/vue'
import LuiSplitter from '../src/LuiSplitter.vue'
import LuiTree, { type TreeNode } from '../src/LuiTree.vue'
import LuiVirtualList, { type VirtualListRange } from '../src/LuiVirtualList.vue'

const files: TreeNode[] = [
  {
    key: 'reports',
    label: 'Reports',
    children: Array.from({ length: 500 }, (_, index) => ({
      key: 'reports/' + index,
      label: 'Run ' + (index + 1) + '.log',
    })),
  },
  { key: 'empty', label: 'Empty folder', children: [] },
  { key: 'summary', label: 'Summary.log' },
  { key: 'archived', label: 'Archived.log', disabled: true },
]
const selected = ref<TreeNode>(files[2])
const lines = Array.from({ length: 1000 }, (_, index) => 'Completed step ' + (index + 1))
const range = ref<VirtualListRange>()
</script>
<template>
  <section>
    <h3>Tree, splitter and virtual list</h3>
    <div class="preview">
      <LuiSplitter :default-size="35" :min-size="20" :max-size="75" handle-label="Resize file tree">
        <template #first>
          <LuiTree v-model="selected" aria-label="Log files" :items="files" v-slot="{ node }">
            <component :is="node.children ? Folder : FileText" :size="14" aria-hidden="true" />
            {{ node.label }}
          </LuiTree>
        </template>
        <template #second>
          <div class="log">
            <strong>{{ selected.label }}</strong>
            <LuiVirtualList
              :key="selected.key"
              :items="lines"
              :item-size="28"
              aria-label="Log entries"
              lazy
              @lazy-load="range = $event"
            >
              <template #item="{ item }">{{ item }}</template>
            </LuiVirtualList>
            <small v-if="range"
              >Rendered {{ range.first + 1 }}–{{ range.last }} of {{ lines.length }}</small
            >
          </div>
        </template>
      </LuiSplitter>
    </div>
  </section>
</template>
<style scoped>
h3 {
  font-size: var(--p-app-lg-font-size);
  margin: 1rem 0 0.25rem;
}
.preview {
  height: 260px;
}
.log {
  display: flex;
  flex-direction: column;
  box-sizing: border-box;
  height: 100%;
  padding: 1rem;
  gap: 0.5rem;
}
</style>
