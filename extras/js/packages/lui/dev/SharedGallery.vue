<script setup lang="ts">
import { ref } from 'vue'
import {
  LuiButton,
  LuiCodeView,
  LuiColumnPicker,
  LuiCopyableValue,
  LuiSwitch,
  LuiTagsInput,
  LuiValueView,
} from '../src'

const columns = ['Run ID', 'Model', 'Time', 'Score']
const selected = ref<string[]>([])
const tags = ref(['production'])
const log = Array.from({ length: 1000 }, (_, index) => 'Epoch ' + (index + 1)).join('\n')
const code = ref('def score(correct, total):\n    return correct / total')
const showCode = ref(false)
const locked = ref(false)
</script>
<template>
  <section>
    <h3>Column picker and tags input</h3>
    <div class="row">
      <LuiColumnPicker
        :columns="columns"
        :selected-columns="selected"
        :disabled-columns="['Run ID']"
        target="Score"
        size="small"
        @edit="selected = $event"
      />
      <output>{{ (selected.length ? selected : columns).join(', ') }}</output>
    </div>
    <LuiTagsInput
      v-model="tags"
      aria-label="Run tags"
      searchable
      placeholder="Type to add tags"
      :items="['production', 'baseline', 'trial']"
      :disabled-values="['production']"
      :items-tooltips="{ production: 'Required tag' }"
    />
    <h3>Copyable values</h3>
    <div class="row">
      <LuiCopyableValue value="6f8a2c01de21" :truncate="8" variant="button" label="Copy run ID" />
      <LuiCopyableValue value="run-42" label="Copy run name" />
    </div>
    <LuiCopyableValue value="uv run train.py --epochs 4" variant="block" label="Copy command" />
    <h3>Value view</h3>
    <LuiValueView title="Run parameters" text='{"epochs":4,"note":"**Baseline**"}' />
    <LuiValueView title="Run log" :text="log" />
    <h3>Code view</h3>
    <div class="row">
      <LuiButton :label="showCode ? 'Hide code' : 'Show code'" @click="showCode = !showCode" />
      <label><LuiSwitch v-model="locked" /> Read only</label>
    </div>
    <LuiCodeView v-if="showCode" v-model="code" aria-label="Python source" :readonly="locked" />
  </section>
</template>
<style scoped>
section {
  display: grid;
  grid-template-columns: minmax(0, 1fr);
  gap: 1rem;
}
h3 {
  font-size: var(--p-app-lg-font-size);
  margin: 1rem 0 0;
}
.row {
  display: flex;
  align-items: center;
  flex-wrap: wrap;
  gap: 1rem;
}
</style>
