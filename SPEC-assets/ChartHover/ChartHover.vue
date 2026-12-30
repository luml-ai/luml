<template>
  <div class="chart-hover">
    <div class="plot">
      <svg class="plot-svg" viewBox="0 0 100 100" preserveAspectRatio="none" aria-hidden="true">
        <line v-for="y in GRID" :key="y" x1="0" x2="100" :y1="y" :y2="y" class="grid" vector-effect="non-scaling-stroke" />
        <template v-if="kind === 'bars'">
          <rect
            v-for="(bar, index) in rows"
            :key="bar.name"
            :x="barX(index)"
            :y="100 - (bar.height ?? 0)"
            :width="barWidth"
            :height="bar.height ?? 0"
            :style="{ fill: bar.color }"
          />
        </template>
        <template v-else>
          <polyline
            v-for="row in rows"
            :key="row.name"
            :points="row.points"
            fill="none"
            :style="{ stroke: row.color }"
            stroke-width="2"
            vector-effect="non-scaling-stroke"
          />
          <line :x1="hoverX" :x2="hoverX" y1="0" y2="100" class="spike" vector-effect="non-scaling-stroke" />
        </template>
      </svg>
      <span
        v-for="row in kind === 'bars' ? [] : rows"
        :key="`dot-${row.name}`"
        class="point"
        :style="{ left: `${hoverX}%`, top: `${row.y}%`, background: row.color }"
      />

      <!-- Metric charts: one card for all runs at the hovered step. -->
      <div v-if="kind === 'metric'" class="card" :style="{ left: `calc(${hoverX}% + 12px)`, top: '8%' }">
        <p class="card-title">
          <span v-if="rows.length === 1" class="dot" :style="{ background: rows[0].color }" />
          step {{ step }}
        </p>
        <p v-for="row in rows" :key="row.name" class="card-row">
          <span v-if="rows.length > 1" class="dot" :style="{ background: row.color }" />
          <b>{{ row.name }}: {{ row.value }}</b>
        </p>
      </div>

      <!-- Cell charts: a bubble in the trace's colour, pointing at the hovered value. -->
      <div
        v-else
        class="bubble"
        :style="{ left: `calc(${bubbleAt.x}% + 8px)`, top: `${bubbleAt.y}%`, '--bubble': bubbleAt.color }"
      >
        <svg class="bubble-arrow" viewBox="0 0 7 12" aria-hidden="true">
          <path d="M0.5,6 L7,1 L7,11 Z" />
        </svg>
        <b>{{ bubbleAt.name }}</b>: {{ bubbleAt.value }}
      </div>
    </div>
  </div>
</template>

<script setup lang="ts">
import { computed } from 'vue'

export type HoverRow = {
  name: string
  value: string
  color: string
  /** Lines: the line's points ("x,y …" in 0–100) and the hovered point's height (0–100, from the top). */
  points?: string
  y?: number
  /** Bars: the bar's height (0–100). */
  height?: number
}

type Props = {
  /** `metric`: the experiment's metric charts (a white card). `line` / `bars`: a cell's charts (a coloured bubble). */
  kind: 'metric' | 'line' | 'bars'
  rows: HoverRow[]
  /** Metric and line charts: where the pointer is (0–100 across) and the step it names. */
  hoverX?: number
  step?: number
  /** Bars and lines: the row the pointer is on. */
  hovered?: number
}

const props = withDefaults(defineProps<Props>(), { hoverX: 60, step: 0, hovered: 0 })

const GRID = [0, 25, 50, 75, 100]
const barWidth = computed(() => 60 / props.rows.length)
const barX = (index: number) => (100 / props.rows.length) * index + 20 / props.rows.length

const bubbleAt = computed(() => {
  const row = props.rows[props.hovered] ?? props.rows[0]
  if (props.kind === 'bars') {
    return { ...row, x: barX(props.hovered) + barWidth.value, y: 100 - (row.height ?? 0) }
  }
  return { ...row, x: props.hoverX, y: row.y ?? 0 }
})
</script>

<style scoped>
.chart-hover {
  padding: 8px 12px 8px 8px;
  font-family: Inter, sans-serif;
}
.plot {
  position: relative;
  height: 220px;
}
.plot-svg {
  display: block;
  width: 100%;
  height: 100%;
  overflow: visible;
}
.grid {
  stroke: var(--p-content-border-color);
  stroke-width: 1;
}
.spike {
  stroke: var(--p-text-muted-color);
  stroke-width: 1;
  stroke-dasharray: 3 3;
}
.point {
  position: absolute;
  width: 8px;
  height: 8px;
  margin: -4px 0 0 -4px;
  border-radius: 50%;
  border: 2px solid var(--p-content-background);
  box-sizing: content-box;
}
/* Metric charts: rounded white card with a soft shadow; "step N" on top, each run in bold. */
.card {
  position: absolute;
  padding: 6px 8px;
  border-radius: 6px;
  border: 1px solid var(--p-content-border-color);
  background: var(--p-content-background);
  color: var(--p-text-muted-color);
  font-size: 12px;
  line-height: 1.5;
  white-space: nowrap;
  filter: drop-shadow(0 2px 2px rgba(0, 0, 0, 0.08)) drop-shadow(0 4px 6px rgba(0, 0, 0, 0.08));
}
.card-title,
.card-row {
  display: flex;
  align-items: center;
  gap: 6px;
  margin: 0;
}
.card-row b {
  color: var(--p-text-color);
  font-weight: 600;
}
.dot {
  width: 8px;
  height: 8px;
  border-radius: 50%;
  flex-shrink: 0;
}
/* Cell charts: white text on the trace colour with a white rim, 6px corners, a slim arrow. */
.bubble {
  --bubble: var(--p-charts-color-1);
  position: absolute;
  transform: translateY(-50%);
  padding: 4px 8px;
  border-radius: 6px;
  border: 1px solid #ffffff;
  background: var(--bubble);
  color: #ffffff;
  font-size: 12px;
  line-height: 1.4;
  white-space: nowrap;
}
.bubble b {
  font-weight: 600;
}
.bubble-arrow {
  position: absolute;
  left: -7px;
  top: 50%;
  width: 7px;
  height: 12px;
  transform: translateY(-50%);
  overflow: visible;
}
.bubble-arrow path {
  fill: var(--bubble);
  stroke: #ffffff;
  stroke-width: 1;
}
</style>
