<template>
  <div class="step-selector">
    <span class="label">Step:</span>
    <LuiSegmentedControl
      joined
      :model-value="filtersStore.granularity"
      :options="GRANULARITY_OPTIONS"
      @update:model-value="filtersStore.setGranularity($event as Granularity)"
    />
  </div>
</template>

<script setup lang="ts">
import { LuiSegmentedControl } from '@luml/lui'
import type { Granularity } from '@/api/monitoring/interfaces'
import { useFiltersStore } from '@/store/filters'
import { GRANULARITY_OPTIONS } from '@/constants/filters'

const filtersStore = useFiltersStore()
</script>

<style scoped>
.step-selector {
  display: flex;
  align-items: center;
  gap: 8px;
}

.label {
  font-size: 14px;
  line-height: 21px;
  color: var(--p-text-color);
}
</style>
