<template>
  <div class="toolbar">
    <LuiInput v-model="search" size="small" placeholder="Search" style="max-width: 237px">
      <template #suffix><Search :size="12" /></template>
    </LuiInput>
    <LuiSelect
      v-model="types"
      :options="ARTIFACT_TYPE_OPTIONS"
      multiple
      compact
      size="small"
      placeholder="Filter by type"
      style="width: 230px"
    />
  </div>
</template>

<script setup lang="ts">
import type { ArtifactTypeEnum } from '@/lib/api/artifacts/interfaces'
import { LuiInput, LuiSelect } from '@luml/lui'
import { Search } from '@lucide/vue'
import { ARTIFACT_TYPE_OPTIONS } from './tracks.const'

const search = defineModel<string>('search')
const types = defineModel<ArtifactTypeEnum[]>('types', { default: () => [] })
</script>

<style scoped>
.toolbar {
  margin-bottom: 16px;
  display: flex;
  align-items: center;
  gap: 12px;
}
</style>
