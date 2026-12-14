<script setup lang="ts">
import { LuiSelect } from '@luml/lui'
import type { AgentRepository } from '@/lib/api/prisma/prisma.interfaces'

defineProps<{
  repositories: AgentRepository[]
  repositoryFilter: string | null
}>()

const emit = defineEmits<{
  'update:repositoryFilter': [value: string | null]
}>()
</script>

<template>
  <div class="board-toolbar">
    <LuiSelect
      :model-value="repositoryFilter"
      :options="repositories.map(({ id, name }) => ({ value: id, label: name }))"
      clearable
      placeholder="All repositories"
      size="small"
      class="repo-filter"
      @update:model-value="
        emit('update:repositoryFilter', typeof $event === 'string' ? $event : null)
      "
    />
  </div>
</template>

<style scoped>
.board-toolbar {
  display: flex;
  align-items: center;
  justify-content: flex-end;
  gap: 12px;
  flex-shrink: 0;
}

.repo-filter {
  width: 200px;
}
</style>
