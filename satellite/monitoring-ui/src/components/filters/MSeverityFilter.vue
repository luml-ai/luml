<template>
  <div class="item">
    <span :id="labelId" class="label">Severity:</span>
    <LuiSegmentedControl
      joined
      :model-value="filtersStore.severity"
      :options="SEVERITY_OPTIONS"
      :aria-labelledby="labelId"
      @update:model-value="filtersStore.setSeverity($event as SeverityFilter)"
    />
  </div>
</template>

<script setup lang="ts">
import { LuiSegmentedControl } from '@luml/lui'
import { useId } from 'vue'
import type { SeverityFilter } from '@/api/monitoring/interfaces'
import { useFiltersStore } from '@/store/filters'
import { SEVERITY_OPTIONS } from '@/constants/filters'

const filtersStore = useFiltersStore()

const labelId = useId()
</script>

<style scoped>
.item {
  display: flex;
  flex-direction: column;
  gap: 4px;
}
</style>
