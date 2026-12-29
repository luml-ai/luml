<template>
  <div class="mb-5">
    <h3 class="text-lg mb-4">{{ label }}s ({{ rows.length }})</h3>
    <div class="flow-card">
      <LuiInput
        v-model="search"
        placeholder="Search"
        :aria-label="'Search ' + plural"
        size="small"
        fluid
      >
        <template #suffix>
          <Search class="mr-4" :size="12" color="var(--p-iconfield-icon-color)" />
        </template>
      </LuiInput>
      <OverviewTable
        :rows="visibleRows"
        :headers="[label, 'Value']"
        :empty="'No ' + plural + ' found'"
      >
        <template #default="{ row }">
          <td :title="row.name">{{ row.name }}</td>
          <td :title="String(row.value)">{{ row.value }}</td>
        </template>
      </OverviewTable>
    </div>
  </div>
</template>

<script setup lang="ts">
import { LuiInput } from '@luml/lui'
import { computed, ref } from 'vue'
import { Search } from '@lucide/vue'
import OverviewTable from './OverviewTable.vue'

const props = defineProps<{
  label: 'Metric' | 'Parameter'
  rows: { name: string; value: string | number }[]
}>()
const plural = computed(() => props.label.toLowerCase() + 's')
const search = ref('')
const visibleRows = computed(() => props.rows.filter((row) => row.name.includes(search.value)))
</script>
