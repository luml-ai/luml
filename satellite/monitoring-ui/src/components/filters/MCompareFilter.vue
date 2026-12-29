<template>
  <div class="item">
    <LuiPopover
      v-model:open="open"
      class="filter-popover"
      :arrow="false"
      align="end"
      @hide="isCustomPending = false"
    >
      <template #trigger>
        <LuiButton
          class="compare-button"
          :class="{ active: filtersStore.isCompareActive }"
          severity="secondary"
          variant="outlined"
        >
          <Repeat :size="14" />
          <span>Compare</span>
        </LuiButton>
      </template>
      <div class="compare-body">
        <span :id="titleId" class="compare-title">Select comparison mode</span>
        <LuiSegmentedControl
          joined
          :model-value="selectedMode"
          :options="COMPARE_OPTIONS"
          :aria-labelledby="titleId"
          fluid
          @update:model-value="onModeChange($event as Compare)"
        />
        <MDateRangeForm
          v-if="selectedMode === Compare.CUSTOM"
          :start="filtersStore.compareStart"
          :end="filtersStore.compareEnd"
          @apply="onApply"
          @cancel="open = false"
        />
      </div>
    </LuiPopover>
  </div>
</template>

<script setup lang="ts">
import { LuiSegmentedControl, LuiButton, LuiPopover } from '@luml/lui'
import { computed, ref, useId } from 'vue'
import { Repeat } from '@lucide/vue'
import { Compare } from '@/api/monitoring/interfaces'
import { useFiltersStore } from '@/store/filters'
import { COMPARE_OPTIONS } from '@/constants/filters'
import MDateRangeForm from './MDateRangeForm.vue'

const filtersStore = useFiltersStore()

const open = ref(false)

const titleId = useId()

const isCustomPending = ref(false)

const selectedMode = computed(() => (isCustomPending.value ? Compare.CUSTOM : filtersStore.compare))

function onModeChange(value: Compare) {
  isCustomPending.value = value === Compare.CUSTOM
  if (value !== Compare.CUSTOM) filtersStore.setCompare(value)
}

function onApply({ start, end }: { start: Date; end: Date }) {
  filtersStore.setCompareRange(start, end)
  isCustomPending.value = false
  open.value = false
}
</script>
<style scoped>
.item {
  display: flex;
  flex-direction: column;
}

.compare-button {
  display: inline-flex;
  align-items: center;
  gap: 8px;
  padding: 8px 10px;
  background-color: var(--p-togglebutton-content-checked-background);
  font-weight: inherit;
}

.compare-body {
  display: flex;
  flex-direction: column;
  gap: 16px;
  width: 290px;
}

.compare-title {
  font-size: 16px;
  font-weight: 500;
  color: var(--p-text-color);
}

.compare-button.active {
  background: var(--p-button-outlined-secondary-active-background);
  border-color: var(--p-button-outlined-secondary-border-color);
  color: var(--p-button-outlined-secondary-color);
}
</style>
