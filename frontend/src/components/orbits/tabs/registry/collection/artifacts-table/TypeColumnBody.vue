<template>
  <LuiTag :severity="ARTIFACT_TYPE_TAGS_CONFIG[data.type]?.severity ?? 'info'">
    <component
      v-if="ARTIFACT_TYPE_TAGS_CONFIG[data.type]"
      :is="ARTIFACT_TYPE_TAGS_CONFIG[data.type]?.icon"
      :size="12"
    />
    {{ ARTIFACT_TYPE_TAGS_CONFIG[data.type]?.text ?? 'Unknown type' }}
  </LuiTag>
</template>

<script setup lang="ts">
import type { ArtifactListed } from '@/lib/api/artifacts/interfaces'
import { LuiTag } from '@luml/lui'
import { ARTIFACT_TYPE_TAGS_CONFIG } from './models-table.data'

interface Props {
  data: ArtifactListed
}

defineProps<Props>()
</script>

<style scoped></style>
