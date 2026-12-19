<script setup lang="ts">
import { computed, ref } from 'vue'
import ComponentGallery from './ComponentGallery.vue'
import { LuiSwitch, LuiTable, type TableColumn, type TableSort, type TableRow } from '../src'

const dark = ref(false)
function changeTheme(value: boolean): void {
  dark.value = value
  document.documentElement.dataset.theme = value ? 'dark' : 'light'
}

const compare = ref(true)
const sort = ref<TableSort>()
const limit = ref(30)
const models = ['Atlas', 'Cedar', 'Finch']
const inputs = Array.from({ length: 400 }, (_, i) => ({
  key: 'input.' + i,
  label: i === 0 ? 'Question' : 'Input ' + (i + 1),
  group: 'Inputs',
}))
const columns = computed<TableColumn[]>(() => [
  { key: 'id', label: 'Eval', span: true, text: false },
  ...(compare.value ? [{ key: 'model', label: 'Model' }] : []),
  {
    key: 'score',
    label: 'Accuracy',
    group: 'Scores',
    sortable: true,
    format: (value) => Number(value).toFixed(3),
  },
  ...inputs,
  { key: 'output', label: 'Response', group: 'Outputs' },
  { key: 'feedback', label: 'Helpfulness', group: 'Feedback' },
])

const evals = Array.from({ length: 300 }, (_, index) => {
  const values = Object.fromEntries(inputs.map(({ key }, i) => [key, `v${(index + i) % 100}`]))
  return models.map((model, i) => ({
    ...values,
    id: 'E' + String(index + 1).padStart(3, '0'),
    model,
    score: ((index * 71 + i * 13 + 47) % 301) / 300,
    'input.0': `Question ${index + 1}. A train leaves the station at 09:00 and travels at a constant speed of ${index + 60} km/h. How far does it travel before it reaches the next station at 11:30? Explain how you calculated the distance.`,
    output: `The train covers ${(index + 60) * 2.5 + i} km.`,
    feedback: i === 0 ? 'Yes' : 'No',
  }))
})
const ordered = computed(() => {
  if (!sort.value) return evals
  const factor = sort.value.direction === 'asc' ? 1 : -1
  return [...evals].sort((a, b) => factor * (a[0].score - b[0].score))
})
const rows = computed<TableRow[]>(() =>
  ordered.value
    .slice(0, limit.value)
    .flatMap((group) => (compare.value ? group : group.slice(0, 1))),
)
</script>

<template>
  <main>
    <header>
      <h1>Eval results</h1>
      <a href="#controls">Component gallery</a>
      <label
        ><LuiSwitch :model-value="dark" aria-label="Dark theme" @update:model-value="changeTheme" />
        Dark theme</label
      >
      <label><input v-model="compare" type="checkbox" /> Compare three models</label>
    </header>
    <p>{{ limit }} of {{ evals.length }} evals · {{ inputs.length }} inputs</p>
    <LuiTable
      name="Eval results"
      :columns="columns"
      :rows="rows"
      :group-by="compare ? 'id' : undefined"
      :pinned-columns="compare ? 2 : 1"
      :sort="sort"
      :has-more="limit < evals.length"
      @sort="sort = $event"
      @load-more="limit += 30"
    />
    <p>
      Drag a column border to resize, or double-click to fit. Double-click a cell or press Enter to
      read it. Use the arrow keys to move and Ctrl/Cmd+C to copy.
    </p>
    <ComponentGallery />
  </main>
</template>

<style>
body {
  margin: 0;
  background: var(--p-form-field-background);
  color: var(--p-text-color);
  font:
    var(--p-app-font-size) / 1.5 system-ui,
    sans-serif;
  accent-color: var(--p-primary-color);
}
a {
  color: var(--p-text-link-color);
}
main {
  padding: clamp(12px, 4vw, 56px);
}
header {
  display: flex;
  align-items: center;
  justify-content: space-between;
  flex-wrap: wrap;
  gap: var(--p-form-field-padding-y);
}
h1 {
  margin: 0;
  font-size: var(--p-overlay-title-font-size);
}
p {
  color: var(--p-text-muted-color);
}
</style>
