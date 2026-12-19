<template>
  <div style="width: 150px">
    <LuiTag :severity="STATUS_TAGS_CONFIG[status]?.severity ?? 'info'" class="tag">
      {{ STATUS_TAGS_CONFIG[status]?.text ?? 'Unknown status' }}
    </LuiTag>
  </div>
</template>

<script setup lang="ts">
import type { ArtifactStatusEnum } from '@/lib/api/artifacts/interfaces'
import { STATUS_TAGS_CONFIG } from './models-table.data'
import { LuiTag } from '@luml/lui'

type Props = {
  status: ArtifactStatusEnum
}

defineProps<Props>()
</script>

<style scoped>
.tag {
  font-weight: 400;
}
</style>
