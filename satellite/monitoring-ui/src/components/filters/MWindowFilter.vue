<template>
  <div class="item">
    <span :id="labelId" class="label">Window:</span>
    <div class="controls">
      <LuiSegmentedControl
        joined
        :model-value="activeWindow"
        :options="WINDOW_OPTIONS"
        :aria-labelledby="labelId"
        @update:model-value="filtersStore.setWindow($event as Window)"
      />
      <LuiPopover
        v-model:open="open"
        class="filter-popover"
        :arrow="false"
        @show="filtersStore.enableCustomMode"
        @hide="filtersStore.cancelCustomMode"
      >
        <template #trigger>
          <LuiToggleButton
            class="custom-button"
            :model-value="filtersStore.isCustomMode"
            :readonly="filtersStore.isCustomMode"
          >
            <CalendarDays :size="16" />
            <span>Custom</span>
          </LuiToggleButton>
        </template>
        <div class="range">
          <span class="range-title">Select custom period</span>
          <MDateRangeForm
            :start="filtersStore.customStart"
            :end="filtersStore.customEnd"
            @apply="onApply"
            @cancel="open = false"
          />
        </div>
      </LuiPopover>
    </div>
  </div>
</template>

<script setup lang="ts">
import { LuiSegmentedControl, LuiToggleButton, LuiPopover } from '@luml/lui'
import { computed, ref, useId } from 'vue'
import { CalendarDays } from '@lucide/vue'
import type { Window } from '@/api/monitoring/interfaces'
import { useFiltersStore } from '@/store/filters'
import { WINDOW_OPTIONS } from '@/constants/filters'
import MDateRangeForm from './MDateRangeForm.vue'

const filtersStore = useFiltersStore()

const labelId = useId()

const activeWindow = computed(() =>
  filtersStore.isCustomRange ? null : filtersStore.selectedWindow,
)

const open = ref(false)

function onApply({ start, end }: { start: Date; end: Date }) {
  filtersStore.setCustomRange(start, end)
  open.value = false
}
</script>

<style scoped>
.item {
  display: flex;
  flex-direction: column;
  gap: 4px;
}

.controls {
  display: flex;
  align-items: center;
  gap: 4px;
}

.controls :deep(.custom-button) {
  border: 1px solid var(--p-togglebutton-border-color);
  overflow: hidden;
}

.range {
  display: flex;
  flex-direction: column;
  gap: 16px;
}

.range-title {
  font-size: 16px;
  font-weight: 500;
}
</style>
