<template>
  <div class="loader">
    <div class="cards">
      <MPanel v-for="index in CARDS_COUNT" :key="index" class="card">
        <template #title>
          <LuiSkeleton width="60%" height="12px" />
        </template>
        <template #content>
          <LuiSkeleton width="40%" height="28px" />
        </template>
        <template #footer>
          <LuiSkeleton width="70%" height="12px" />
        </template>
      </MPanel>
    </div>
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
    <div class="charts">
      <div v-for="index in CHARTS_COUNT" :key="index" class="chart">
        <div class="chart-header">
          <div class="chart-titles">
            <LuiSkeleton width="140px" height="14px" />
            <LuiSkeleton width="180px" height="12px" />
          </div>
          <LuiSkeleton size="20px" />
        </div>
        <LuiSkeleton :height="`${CHART_HEIGHT}px`" />
      </div>
    </div>
    <MPanel class="card">
      <template #content>
        <div class="features-header">
          <LuiSkeleton width="160px" height="14px" />
          <LuiSkeleton width="200px" height="12px" />
        </div>
        <div class="features">
          <div v-for="index in FEATURES_COUNT" :key="index" class="feature">
            <div class="feature-head">
              <LuiSkeleton width="80px" height="14px" />
              <LuiSkeleton width="70px" height="14px" />
            </div>
            <LuiSkeleton height="6px" border-radius="6px" />
          </div>
        </div>
      </template>
    </MPanel>
  </div>
</template>

<script setup lang="ts">
import MPanel from '@/components/MPanel.vue'
import { LuiSkeleton } from '@luml/lui'
import { CHART_HEIGHT } from '@/constants/charts'

const CARDS_COUNT = 6
const ALERTS_COUNT = 3
const FEATURES_COUNT = 3
const CHARTS_COUNT = 3
</script>

<style scoped>
.loader {
  display: flex;
  flex-direction: column;
  gap: 20px;
}

.cards {
  --cards-gap: 16px;
  display: flex;
  flex-wrap: wrap;
  gap: var(--cards-gap);
}

.cards > * {
  flex: 1 1 max(130px, (100% - 5 * var(--cards-gap)) / 6);
}

.card {
  gap: 8px;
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

.charts {
  --charts-gap: 16px;
  display: grid;
  grid-template-columns: repeat(
    auto-fit,
    minmax(max(260px, (100% - 2 * var(--charts-gap)) / 3), 1fr)
  );
  gap: var(--charts-gap);
}

.chart {
  display: flex;
  flex-direction: column;
  gap: 16px;
  padding: 16px 20px;
  border: 1px solid var(--p-content-border-color);
  border-radius: var(--p-card-border-radius);
  background: var(--p-card-background);
  box-shadow: var(--p-card-shadow);
}

.chart-header {
  display: flex;
  align-items: flex-start;
  justify-content: space-between;
  gap: 16px;
}

.chart-titles {
  display: flex;
  flex-direction: column;
  gap: 4px;
}

.features-header {
  display: flex;
  flex-direction: column;
  gap: 4px;
  margin-bottom: 24px;
}

.features {
  display: flex;
  flex-direction: column;
  gap: 16px;
}

.feature {
  display: flex;
  flex-direction: column;
  gap: 8px;
}

.feature-head {
  display: flex;
  align-items: center;
  justify-content: space-between;
  gap: 16px;
}
</style>
