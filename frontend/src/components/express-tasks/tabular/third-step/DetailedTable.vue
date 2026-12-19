<template>
  <div>
    <header class="card-header">
      <h3 class="card-title">
        Detailed view
        <triangle-alert
          v-if="isTrainMode"
          :size="20"
          class="warning-icon"
          v-tooltip="
            'Cross-validation was used due to insufficient test data. The sample is from the training set.'
          "
        />
      </h3>
      <div class="detailed-actions">
        <LuiButton
          variant="text"
          severity="secondary"
          aria-label="Expand detailed view"
          @click="maximizeTable = true"
          :style="{ width: '20px', height: '20px' }"
        >
          <template #icon>
            <Maximize2 :size="20" />
          </template>
        </LuiButton>
      </div>
    </header>
    <PreviewRows
      v-if="values.length"
      class="table"
      aria-label="Detailed view"
      compact
      :columns="columns"
      :heading="heading"
      :rows="values"
    />
    <LuiDialog
      v-model:visible="maximizeTable"
      header="Detailed view"
      style="width: 100vw; max-width: 100vw; height: 100dvh; max-height: 100dvh"
    >
      <template #close-icon><Minimize2 /></template>
      <PreviewRows
        v-if="values.length"
        aria-label="Detailed view"
        compact
        :columns="columns"
        :heading="heading"
        :rows="values"
        class="table expanded"
      />
    </LuiDialog>
  </div>
</template>

<script setup lang="ts">
import { LuiButton, LuiDialog } from '@luml/lui'
import { computed, ref } from 'vue'
import { Maximize2, Minimize2, TriangleAlert } from '@lucide/vue'
import PreviewRows from '@/components/table-view/PreviewRows.vue'
import { cutStringOnMiddle } from '@/helpers/helpers'

const props = defineProps<{
  values: Record<string, unknown>[]
  isTrainMode: boolean
}>()

const maximizeTable = ref(false)
const columns = computed(() => Object.keys(props.values[0] ?? {}))

function heading(column: string): string {
  return column === '<=PREDICTED=>' ? 'Prediction' : cutStringOnMiddle(column)
}
</script>

<style scoped>
.card-header {
  display: flex;
  justify-content: space-between;
  align-items: center;
  margin-bottom: 16px;
}

.card-title {
  font-size: 20px;
}

.detailed-actions {
  display: flex;
  align-items: center;
  gap: 24px;
}

.table {
  --column-width: 9rem;
  border: 1px solid var(--p-datatable-body-cell-border-color);
  border-radius: 8px;
  height: 19rem;
}

.expanded {
  height: calc(100dvh - 120px);
}

.warning-icon {
  color: var(--p-badge-danger-background);
}
</style>
