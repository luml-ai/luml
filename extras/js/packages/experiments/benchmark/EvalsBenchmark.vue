<script setup lang="ts">
import { onMounted, ref } from 'vue'
import EvalsTable from '@/components/evals/EvalsTable.vue'
import { tableProps } from './data'

const scrollSteps = 60
const scrollRows = 15
const rowHeight = 44
const mounted = ref(false)
const renderTime = ref('Rendering…')
const frameRate = ref('Pending')

function frame(): Promise<number> {
  return new Promise(requestAnimationFrame)
}

onMounted(async () => {
  await frame()
  const start = performance.now()
  mounted.value = true
  await frame()
  const viewport = document.querySelector<HTMLElement>('.viewport')
  if (!viewport?.querySelector('tbody .id-cell')) {
    renderTime.value = 'No rows rendered'
    frameRate.value = 'Unavailable'
    return
  }
  renderTime.value = Math.round(performance.now() - start) + ' ms'
  frameRate.value = 'Scrolling…'
  await frame()
  const scrollStart = performance.now()
  for (let step = 1; step <= scrollSteps; step++) {
    viewport.scrollTop = (step * scrollRows * rowHeight) / scrollSteps
    await frame()
  }
  frameRate.value = ((scrollSteps * 1000) / (performance.now() - scrollStart)).toFixed(1) + ' FPS'
})
</script>

<template>
  <main>
    <h1>Evals table benchmark</h1>
    <p>
      10,000 evals × 300 columns. The table scrolls down {{ scrollRows }} rows in
      {{ scrollSteps }} steps.
    </p>
    <section>
      <h2>lui</h2>
      <dl aria-live="polite">
        <div>
          <dt>Time to first render</dt>
          <dd>{{ renderTime }}</dd>
        </div>
        <div>
          <dt>Scroll frame rate</dt>
          <dd>{{ frameRate }}</dd>
        </div>
      </dl>
      <EvalsTable v-if="mounted" v-bind="tableProps" />
    </section>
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
</style>
