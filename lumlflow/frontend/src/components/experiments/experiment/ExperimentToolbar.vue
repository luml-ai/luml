<template>
  <div class="pb-5 flex justify-between items-center max-sm:flex-wrap max-sm:gap-2">
    <div class="flex items-center gap-8">
      <div class="tabular-nums">{{ experimentsStore.selectedExperiments.length }} Selected</div>
      <ExperimentButtons />
    </div>
    <div class="flex gap-2 grow justify-end">
      <LuiColumnPicker
        size="small"
        :columns="experimentsStore.tableColumns"
        :selected-columns="experimentsStore.visibleColumns"
        @edit="experimentsStore.setVisibleColumns"
      />
      <div class="max-w-sm w-full">
        <LuiSelect
          :model-value="search"
          :options="suggestions"
          :item-size="32"
          placeholder="metrics.rmse < 1"
          aria-label="Search experiments"
          size="small"
          fluid
          editable
          open-on-focus
          hide-empty
          :invalid="searchInputData.invalid"
          @update:model-value="search = String($event ?? '')"
        >
          <template #prefix>
            <Info
              tabindex="0"
              v-tooltip.left="searchInputData.tooltipText"
              :size="12"
              :color="searchInputData.iconColor"
            />
          </template>
          <template #trigger-icon>
            <Search :size="12" :color="searchInputData.iconColor" />
          </template>
        </LuiSelect>
      </div>
    </div>
  </div>
</template>

<script setup lang="ts">
import { computed, ref, watch } from 'vue'
import { LuiColumnPicker, LuiSelect, useToast } from '@luml/lui'
import { Search, Info } from '@lucide/vue'
import { useExperimentsStore } from '@/store/experiments'
import { AUTOCOMPLETE_TOOLTIP } from './experiment.const'
import { apiService } from '@/api/api.service'
import { errorToast } from '@/toasts'
import { useDebounceFn } from '@vueuse/core'
import ExperimentButtons from './ExperimentButtons.vue'

const experimentsStore = useExperimentsStore()
const toast = useToast()
const search = ref(experimentsStore.queryParams.search || '')
const error = ref<string | null>(null)
const suggestions = computed(() =>
  [
    ...experimentsStore.dynamicMetrics.map((metric) => ({
      label: 'metrics.' + metric,
      group: 'Metrics',
    })),
    ...experimentsStore.staticParams.map((param) => ({
      label: 'params.' + param,
      group: 'Parameters',
    })),
  ]
    .filter((option) => option.label.includes(search.value))
    .map((option) => ({ ...option, value: option.label })),
)

const searchInputData = computed(() => {
  if (error.value) {
    return {
      tooltipText: error.value,
      iconColor: 'var(--p-message-error-color)',
      invalid: true,
    }
  } else {
    return {
      tooltipText: AUTOCOMPLETE_TOOLTIP,
      iconColor: 'var(--p-iconfield-icon-color)',
      invalid: false,
    }
  }
})

async function onSearch() {
  try {
    const valid = await validateSearch(search.value)
    if (!valid) {
      return
    }
    experimentsStore.setQueryParams({ ...experimentsStore.queryParams, search: search.value })
  } catch (e) {
    toast.add(errorToast(e, 'Invalid search query'))
  }
}

async function validateSearch(query: string) {
  const response = await apiService.validateExperimentSearch(query)
  if (!response.valid) {
    error.value = response.error
  } else {
    error.value = null
  }
  return response.valid
}

const debouncedOnSearch = useDebounceFn(onSearch, 500)

watch(search, debouncedOnSearch)
</script>
