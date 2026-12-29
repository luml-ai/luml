<template>
  <span class="version-label">
    <template v-if="follows">
      <LuiTag :severity="getStageTagSeverity(follows)">{{ follows }}</LuiTag>
      <span class="muted">{{ version == null ? 'no version' : `now v${version}` }}</span>
    </template>
    <span v-else-if="version != null">v{{ version }}</span>
  </span>
</template>

<script setup lang="ts">
import { LuiTag } from '@luml/lui'
import { getStageTagSeverity } from '@/components/tracks/tracks.const'

// A followed stage reads as its tag with the version it is on now; a pinned version alone.
defineProps<{ version?: number | null; follows?: string | null }>()
</script>

<style scoped>
.version-label {
  display: inline-flex;
  align-items: center;
  gap: 8px;
}
.muted {
  font-size: 12px;
  color: var(--p-text-muted-color);
}
</style>
