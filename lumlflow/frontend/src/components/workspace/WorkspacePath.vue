<template>
  <LuiBreadcrumb :items="crumbs" class="pl-0! whitespace-nowrap overflow-auto">
    <template #item="{ item }">
      <a v-if="item.path" class="flex" href="#" @click.prevent="emit('navigate', item.path)">
        {{ item.label }}
      </a>
      <template v-else>{{ item.label }}</template>
    </template>
  </LuiBreadcrumb>
</template>

<script setup lang="ts">
import { computed } from 'vue'
import { LuiBreadcrumb } from '@luml/lui'
import { useWorkspaceStore } from '@/store/workspace'
import { pathSegments } from '@/helpers/path'

const props = defineProps<{ path?: string }>()
const workspaceStore = useWorkspaceStore()
const emit = defineEmits<{ navigate: [path: string] }>()

// Every ancestor is a link; the location shown (by default the listed directory) is plain text.
const crumbs = computed(() => {
  const location = props.path ?? workspaceStore.currentDirectory ?? ''
  const segments = pathSegments(location)
  if (location.startsWith('/')) segments.unshift({ name: '/', path: '/' })
  return segments.map(({ name, path }, index) => ({
    label: name,
    path: index < segments.length - 1 ? path : undefined,
  }))
})
</script>
