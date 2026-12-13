<script setup lang="ts">
import { onMounted, ref } from 'vue'
import EvalsTable from '@/components/evals/EvalsTable.vue'
import PrimeEvalsTable from './PrimeEvalsTable.vue'
import { tableProps } from './data'

const tables = [
  { name: 'PrimeVue', component: PrimeEvalsTable, viewport: '.p-virtualscroller' },
  { name: 'lui', component: EvalsTable, viewport: '.viewport' },
]
const scrollSteps = 60
const scrollRows = 15
const rowHeight = 44
const mounted = ref(0)
const renderTimes = ref<string[]>([])
const frameRates = ref<string[]>([])

function frame(): Promise<number> {
  return new Promise(requestAnimationFrame)
}

onMounted(async () => {
  const viewports: { index: number; viewport: HTMLElement }[] = []
  // Mount separately so neither render time includes the other table's work.
  for (const [index, table] of tables.entries()) {
    await frame()
    const start = performance.now()
    mounted.value++
    await frame()
    const elapsed = performance.now() - start
    const viewport = document.querySelector<HTMLElement>(table.viewport)
    if (!viewport?.querySelector('tbody .id-cell')) {
      renderTimes.value[index] = 'No rows rendered'
      frameRates.value[index] = 'Unavailable'
      continue
    }
    renderTimes.value[index] = Math.round(elapsed) + ' ms'
    viewports.push({ index, viewport })
  }

  for (const { index, viewport } of viewports) {
    if (viewport.scrollHeight - viewport.clientHeight < scrollRows * rowHeight) {
      frameRates.value[index] = 'Unavailable'
      continue
    }
    frameRates.value[index] = 'Scrolling…'
    await frame()
    // A scroll handler can block after the frame timestamp, so time the completed updates.
    const start = performance.now()
    for (let step = 1; step <= scrollSteps; step++) {
      viewport.scrollTop = (step * scrollRows * rowHeight) / scrollSteps
      await frame()
    }
    const elapsed = performance.now() - start
    frameRates.value[index] = ((scrollSteps * 1000) / elapsed).toFixed(1) + ' FPS'
  }
})
</script>

<template>
  <main>
    <h1>Evals table benchmark</h1>
    <p>
      10,000 evals × 300 columns. Each table scrolls down {{ scrollRows }} rows in
      {{ scrollSteps }} steps, one at a time.
    </p>
    <div class="comparison">
      <section v-for="(table, index) in tables" :key="table.name">
        <h2>{{ table.name }}</h2>
        <dl aria-live="polite">
          <div>
            <dt>Time to first render</dt>
            <dd>{{ renderTimes[index] ?? (mounted > index ? 'Rendering…' : 'Waiting') }}</dd>
          </div>
          <div>
            <dt>Scroll frame rate</dt>
            <dd>{{ frameRates[index] ?? 'Pending' }}</dd>
          </div>
        </dl>
        <component :is="table.component" v-if="mounted > index" v-bind="tableProps" />
      </section>
    </div>
  </main>
</template>

<style scoped>
main {
  padding: 2rem;
  color: var(--p-text-color);
  background: var(--p-surface-50);
  min-height: 100vh;
}
h1,
h2,
dd {
  font-weight: 600;
  font-size: 1.25rem;
}
h1 {
  font-size: 1.75rem;
}
p,
dt {
  margin-block: 0.5rem;
  color: var(--p-text-muted-color);
}
.comparison,
dl {
  display: grid;
  grid-template-columns: repeat(2, minmax(0, 1fr));
  gap: 1rem;
  margin-top: 1.5rem;
}
section {
  padding: 1rem;
  background: var(--p-surface-0);
  border: 1px solid var(--p-surface-200);
  border-radius: var(--p-content-border-radius);
}
dl {
  margin: 0.5rem 0 1.5rem;
  font-variant-numeric: tabular-nums;
}
dt {
  font-size: 0.875rem;
}
:deep(.toolbar) {
  display: none;
}
:deep(.table-wrapper) {
  padding-top: calc(1rem + var(--p-form-field-padding-y));
}
</style>
