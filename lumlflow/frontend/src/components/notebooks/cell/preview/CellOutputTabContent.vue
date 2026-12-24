<template>
  <p v-if="content.status === 'loading'" class="text-sm text-muted-color">Loading…</p>
  <p v-else-if="content.status === 'error'" class="text-sm text-muted-color">
    {{ content.message }}
  </p>
  <CellPreviewBlocks
    v-else-if="content.status === 'ready'"
    :blocks="content.blocks"
    :tracker="content.tracker"
    :truncated="content.truncated"
    :compact="compact"
    :slug="slug"
    :output="output"
  />
</template>

<script setup lang="ts">
import type { CellOutputTabContentProps } from './preview.interface'
import CellPreviewBlocks from './CellPreviewBlocks.vue'

defineProps<CellOutputTabContentProps>()
</script>

<style scoped></style>
