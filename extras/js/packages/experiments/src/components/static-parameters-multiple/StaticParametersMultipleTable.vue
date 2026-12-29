<template>
  <LuiTable
    name="Compare parameters"
    :rows="data"
    :columns="columns"
    :style="{ maxHeight: scrollHeight }"
  >
    <template #cell="{ text }">
      <span v-tooltip.top="text">{{ text }}</span>
    </template>
  </LuiTable>
</template>

<script setup lang="ts">
import type { ModelsInfo } from '../../interfaces/interfaces'
import { LuiTable, vTooltip, type TableColumn, type TableRow } from '@luml/lui'
import { computed } from 'vue'

const props = defineProps<{
  data: TableRow[]
  scrollHeight: string
  modelsInfo: ModelsInfo
}>()

const columns = computed<TableColumn[]>(() => {
  const keys = Object.keys(props.modelsInfo)
  return ['Parameters', ...keys].map((key) => ({
    key,
    label: key === 'Parameters' ? key : (props.modelsInfo[key]?.name ?? '-'),
    text: true,
    format: (value) => (Array.isArray(value) ? value.join(', ') : String(value ?? '')),
  }))
})
</script>
