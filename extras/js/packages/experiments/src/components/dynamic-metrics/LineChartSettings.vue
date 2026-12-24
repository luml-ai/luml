<template>
  <div class="chart-settings">
    <span class="setting-label">X axis</span>
    <Select
      aria-label="X axis"
      :model-value="view.xAxis ?? 'step'"
      @update:model-value="emit('change', { xAxis: $event })"
      :options="[
        { label: 'Step', value: 'step' },
        { label: 'Time from start', value: 'time' },
      ]"
      option-label="label"
      option-value="value"
      size="small"
    />
    <span class="setting-label">Smoothing</span>
    <Slider
      aria-label="Smoothing"
      class="smoothing-track"
      :model-value="Math.round((view.smoothing ?? 0) * 100)"
      @update:model-value="emit('change', { smoothing: Number($event) / 100 })"
      :min="0"
      :max="99"
    />
    <span class="setting-value">{{ view.smoothing ?? 0 }}</span>
  </div>
</template>

<script setup lang="ts">
import { Select, Slider } from 'primevue'
import type { PanelView } from '@/panels/storage'

type Settings = Pick<PanelView, 'xAxis' | 'smoothing'>
defineProps<{ view: Settings }>()
const emit = defineEmits<{ change: [settings: Settings] }>()
</script>

<style scoped>
.chart-settings {
  display: flex;
  align-items: center;
  gap: 8px;
  font-size: 14px;
  margin-right: auto;
  padding-left: 12px;
  flex-wrap: wrap;
}
.setting-label {
  color: var(--p-text-muted-color);
}
.setting-label:not(:first-child) {
  margin-left: 12px;
}
.smoothing-track {
  width: 120px;
  margin: 0 6px;
}
.setting-value {
  min-width: 28px;
  font-variant-numeric: tabular-nums;
}
</style>
