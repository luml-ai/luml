<template>
  <div class="loader">
    <MPanel class="card">
      <template #content>
        <template v-for="index in ALERTS_COUNT" :key="index">
          <hr v-if="index > 1" class="divider" />
          <div class="alert">
            <div class="alert-title">
              <LuiSkeleton shape="circle" size="14px" />
              <LuiSkeleton width="140px" height="14px" />
            </div>
            <LuiSkeleton width="220px" height="12px" />
          </div>
        </template>
      </template>
    </MPanel>
    <MTableCard>
      <div class="table">
        <div
          v-for="index in ROWS_COUNT + 1"
          :key="index"
          class="row"
          :class="{ head: index === 1 }"
        >
          <LuiSkeleton width="60%" height="14px" />
          <LuiSkeleton width="50%" height="14px" />
          <LuiSkeleton width="50%" height="14px" />
          <LuiSkeleton width="70%" height="14px" />
          <LuiSkeleton width="60px" height="18px" />
        </div>
      </div>
    </MTableCard>
  </div>
</template>

<script setup lang="ts">
import MPanel from '@/components/MPanel.vue'
import { LuiSkeleton } from '@luml/lui'
import MTableCard from '@/components/MTableCard.vue'
import { DATA_QUALITY_COLUMN_WIDTHS } from '@/constants/data-quality'

const ALERTS_COUNT = 2
const ROWS_COUNT = 6

const gridColumns = Object.values(DATA_QUALITY_COLUMN_WIDTHS)
  .map((width) => `${width}fr`)
  .join(' ')
</script>

<style scoped>
.loader {
  display: flex;
  flex-direction: column;
  gap: 20px;
}

.alert {
  display: flex;
  align-items: center;
  justify-content: space-between;
  gap: 16px;
  height: 22px;
}

.alert-title {
  display: flex;
  align-items: center;
  gap: 4px;
}

.table {
  overflow: hidden;
}

.row {
  display: grid;
  grid-template-columns: v-bind(gridColumns);
  align-items: center;
  height: 44px;
  padding: 0 16px;
  column-gap: 32px;
  border-bottom: 1px solid var(--p-datatable-body-cell-border-color);
}

.row.head {
  background: var(--p-datatable-header-cell-background);
}
</style>
