<template>
  <div class="item">
    <span class="label">Refresh:</span>
    <div class="controls">
      <LuiSegmentedControl
        joined
        :model-value="filtersStore.autoRefresh"
        :options="AUTO_REFRESH_OPTIONS"
        aria-label="Auto-refresh"
        @update:model-value="filtersStore.setAutoRefresh($event as AutoRefresh)"
      />
      <LuiButton
        class="refresh-button"
        severity="secondary"
        variant="outlined"
        aria-label="Refresh"
        @click="onRefresh"
      >
        <RotateCcw
          :size="16"
          class="refresh-icon"
          :class="{ spinning: isTurnInProgress }"
          @animationiteration="isTurnInProgress = filtersStore.isLoading"
        />
      </LuiButton>
    </div>
  </div>
</template>

<script setup lang="ts">
import { LuiSegmentedControl, LuiButton } from '@luml/lui'
import { ref } from 'vue'
import { RotateCcw } from '@lucide/vue'
import type { AutoRefresh } from '@/types/filters'
import { useFiltersStore } from '@/store/filters'
import { AUTO_REFRESH_OPTIONS } from '@/constants/filters'

const filtersStore = useFiltersStore()

const isTurnInProgress = ref(false)

function onRefresh() {
  isTurnInProgress.value = true
  filtersStore.refresh()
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

.refresh-button {
  padding: 10px;
  background-color: var(--p-togglebutton-content-checked-background);
  font-weight: inherit;
}

.refresh-icon.spinning {
  animation: refresh-spin 0.5s linear infinite;
}

@keyframes refresh-spin {
  from {
    transform: rotate(0deg);
  }
  to {
    transform: rotate(-360deg);
  }
}

@media (prefers-reduced-motion: reduce) {
  .refresh-icon.spinning {
    animation: none;
  }
}
</style>
