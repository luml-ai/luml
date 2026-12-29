<template>
  <div v-if="inline" class="inline-panel">
    <header>
      <span class="inline-title" :title="title">{{ title }}</span>
      <PlotStatusIcons
        :shown-every="shownEvery"
        :aggregation-steps="aggregationSteps"
        :error="error"
      />
      <LuiProgressSpinner v-if="loading && !unavailable" class="header-spinner" stroke-width="6" />
      <slot name="actions" />
    </header>
    <p v-if="unavailable">{{ unavailable }}</p>
    <slot v-else />
  </div>
  <UiCard v-else :title="title">
    <template #header-left>
      <div class="header-left">
        <h3 class="card__title" :title="title">{{ title }}</h3>
        <LuiTag v-if="logScale" value="log scale" severity="secondary" class="scale-tag" />
        <PlotStatusIcons
          :shown-every="shownEvery"
          :aggregation-steps="aggregationSteps"
          :error="error"
        />
      </div>
    </template>
    <template #header-right>
      <div class="header-right">
        <LuiProgressSpinner v-if="loading" class="header-spinner" stroke-width="6" />
        <slot name="actions" />
        <LuiButton aria-label="Maximize" severity="secondary" variant="text" @click="scaled = true">
          <template #icon>
            <Maximize2 :size="14" />
          </template>
        </LuiButton>
      </div>
    </template>
    <UiScalable v-model="scaled" :title="title">
      <slot></slot>
      <template #scaled>
        <slot name="scaled"><slot /></slot>
      </template>
    </UiScalable>
  </UiCard>
</template>

<script setup lang="ts">
import { ref, watch } from 'vue'
import { Maximize2 } from '@lucide/vue'
import { LuiButton, LuiProgressSpinner, LuiTag } from '@luml/lui'
import UiCard from '../ui/UiCard.vue'
import UiScalable from '../ui/UiScalable.vue'
import PlotStatusIcons from './PlotStatusIcons.vue'

type Props = {
  title: string
  inline?: boolean
  unavailable?: string
  logScale?: boolean
  /** Shown as a small spinner: the chart keeps what it shows until the new data arrives. */
  loading: boolean
  /** Steps per bucket of the aggregated data on screen; null when nothing is aggregated. */
  aggregationSteps: number | null
  shownEvery?: number
  /** A failed read; the chart keeps showing what it has next to it. */
  error?: string | null
}

type Emits = {
  scale: []
}

withDefaults(defineProps<Props>(), { error: null })
const emits = defineEmits<Emits>()

const scaled = ref(false)

watch(scaled, (val) => {
  if (val) emits('scale')
})
</script>

<style scoped>
.inline-panel {
  display: flex;
  flex-direction: column;
  gap: 0.5rem;
  font-size: 0.875rem;
  min-width: 0;
}
.inline-panel header {
  display: flex;
  align-items: center;
  gap: 0.5rem;
  min-height: 2rem;
}
.inline-title {
  margin-right: auto;
  font-weight: 500;
  overflow: hidden;
  text-overflow: ellipsis;
  white-space: nowrap;
}
.inline-panel p {
  padding: 1rem 0;
  color: var(--p-text-muted-color);
}
.header-left {
  min-width: 0;
  display: flex;
  align-items: center;
  gap: 8px;
  height: 39px;
}

.header-right {
  display: flex;
  align-items: center;
  gap: 4px;
}

.scale-tag {
  flex-shrink: 0;
}

.header-spinner {
  width: 16px;
  height: 16px;
}

.card__title {
  white-space: nowrap;
  text-overflow: ellipsis;
  overflow: hidden;
  font-size: 20px;
}
</style>
