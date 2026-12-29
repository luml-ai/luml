<template>
  <LuiPopover :arrow="false" class="w-90">
    <template #trigger>
      <LuiButton
        variant="outlined"
        severity="secondary"
        size="small"
        class="settings-button"
        aria-label="Notebook settings"
      >
        <template #icon> <Bolt :size="12" /> </template>
      </LuiButton>
    </template>
    <div class="content">
      <div class="content-column">
        <label class="label">Reactivity</label>
        <LuiSegmentedControl
          :model-value="flowStore.reactivity"
          :options="NOTEBOOK_REACTIVITY_OPTIONS"
          aria-label="Reactivity"
          size="small"
          @update:model-value="onReactivityChange"
        />
      </div>
      <div v-if="flowStore.reactivity === 'auto'" class="content-column">
        <label class="label">Auto below</label>
        <LuiNumberInput
          :model-value="flowStore.autoThresholdSeconds"
          :min="1"
          :max="3600"
          suffix=" (s)"
          size="small"
          placeholder="5 (s)"
          fluid
          aria-label="Auto below (seconds)"
          @update:model-value="onThresholdChange"
        />
      </div>
    </div>
    <p class="text">{{ reactivityHint }}</p>
  </LuiPopover>
</template>

<script setup lang="ts">
import { LuiButton, LuiNumberInput, LuiSegmentedControl, LuiPopover } from '@luml/lui'
import { Bolt } from '@lucide/vue'
import { computed } from 'vue'
import { useFlowStore } from '@/store/flow'
import { NOTEBOOK_REACTIVITY_HINTS, NOTEBOOK_REACTIVITY_OPTIONS } from './notebooks.const'

const flowStore = useFlowStore()

const reactivityHint = computed(() => NOTEBOOK_REACTIVITY_HINTS[flowStore.reactivity])

function onReactivityChange(value: unknown): void {
  if (value === 'lazy' || value === 'auto') flowStore.setReactivity(value)
}

function onThresholdChange(value: number | null | undefined): void {
  if (value != null) flowStore.setAutoThresholdSeconds(value)
}
</script>

<style scoped>
@reference "@/assets/css/index.css";

.settings-button {
  @apply p-0 h-10! w-10!;
}
.content {
  @apply grid grid-cols-2 gap-4 mb-5;
}
.content-column {
  @apply flex flex-col gap-2;
}
.label {
  @apply text-sm font-medium text-color;
}
.text {
  @apply text-sm text-muted-color;
}
</style>
