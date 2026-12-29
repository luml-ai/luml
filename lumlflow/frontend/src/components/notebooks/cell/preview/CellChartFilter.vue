<template>
  <LuiPopover v-model:open="popoverOpen" :arrow="false" @show="resetDraft" class="nowheel nodrag">
    <template #trigger>
      <LuiButton
        v-tooltip.top="'Choose metrics'"
        variant="outlined"
        severity="secondary"
        class="section-action"
        aria-label="Choose metrics"
      >
        <template #icon>
          <Settings2 :size="14" />
        </template>
      </LuiButton>
    </template>
    <div class="filter">
      <ul class="filter-list">
        <li v-for="(metric, index) in metrics" :key="index" class="filter-row">
          <LuiSwitch
            :model-value="!draft.has(index)"
            :id="`metric-${uid}-${index}`"
            @update:model-value="(on: boolean) => toggle(index, on)"
          />
          <span class="filter-dot" :style="{ background: metric.color }" />
          <label :for="`metric-${uid}-${index}`" class="filter-name">{{ metric.name }}</label>
        </li>
      </ul>
      <LuiButton
        label="Apply"
        size="small"
        class="filter-apply"
        :disabled="draft.size === metrics.length"
        @click="apply"
      />
    </div>
  </LuiPopover>
</template>

<script setup lang="ts">
import type { CellChartFilterProps } from './preview.interface'
import { ref, useId } from 'vue'
import { LuiButton, LuiPopover, LuiSwitch } from '@luml/lui'
import { Settings2 } from '@lucide/vue'

defineProps<CellChartFilterProps>()

const hidden = defineModel<Set<number>>('hidden', { required: true })

const uid = useId()

const popoverOpen = ref(false)
const draft = ref(new Set<number>())

function resetDraft(): void {
  draft.value = new Set(hidden.value)
}

function toggle(index: number, on: boolean) {
  const next = new Set(draft.value)
  if (on) next.delete(index)
  else next.add(index)
  draft.value = next
}

function apply() {
  hidden.value = new Set(draft.value)
  popoverOpen.value = false
}
</script>

<style scoped>
@reference "@/assets/css/index.css";

.filter {
  @apply flex flex-col gap-3 min-w-48 max-w-72;
}
.filter-list {
  @apply flex flex-col gap-2 max-h-60 overflow-y-auto pr-1;
}
.filter-row {
  @apply flex items-center gap-2 text-sm;
}
.filter-dot {
  @apply w-2 h-2 rounded-full shrink-0;
}
.filter-name {
  @apply truncate cursor-pointer;
}
.filter-apply {
  @apply self-end;
}
</style>
