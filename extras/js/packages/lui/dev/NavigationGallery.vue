<script setup lang="ts">
import { ref } from 'vue'
import { FolderOpen } from '@lucide/vue'
import LuiAccordion from '../src/LuiAccordion.vue'
import LuiBreadcrumb from '../src/LuiBreadcrumb.vue'
import LuiButton from '../src/LuiButton.vue'
import LuiPaginator from '../src/LuiPaginator.vue'
import LuiStepper from '../src/LuiStepper.vue'
import LuiTabs from '../src/LuiTabs.vue'

const tabs = [
  { label: 'Overview', value: 'overview', description: '12 runs in this experiment' },
  { label: 'Charts', value: 'charts', disabled: true },
  { label: 'Metrics', value: 'metrics', description: 'Accuracy 92%' },
]
const sections = [
  { label: 'Parameters', value: 'params', description: 'Learning rate 0.01' },
  { label: 'Artifacts', value: 'artifacts', description: 'model.json' },
]
const steps = [{ label: 'Data' }, { label: 'Training' }, { label: 'Results', disabled: true }]
const expanded = ref(['params'])
const first = ref(0)
</script>

<template>
  <div class="navigation-gallery">
    <section>
      <h3>Breadcrumb</h3>
      <LuiBreadcrumb :items="[{ label: 'Gallery', href: '#controls' }, { label: 'Navigation' }]" />
      <h3>Tabs</h3>
      <LuiTabs :items="tabs" aria-label="Experiment">
        <template #default="{ item }">{{ item.description }}</template>
      </LuiTabs>
    </section>
    <section>
      <h3>Accordion</h3>
      <LuiAccordion v-model="expanded" :items="sections" multiple>
        <template #header="{ item }">
          <span class="label"><FolderOpen :size="14" />{{ item.label }}</span>
        </template>
        <template #default="{ item }">{{ item.description }}</template>
      </LuiAccordion>
    </section>
    <section>
      <h3>Stepper</h3>
      <LuiStepper v-slot="{ step, activate }" :items="steps" aria-label="Training setup">
        <LuiButton
          v-if="step === 1"
          size="small"
          label="Continue to training"
          @click="activate(2)"
        />
        <LuiButton v-else size="small" label="Back to data" @click="activate(1)" />
      </LuiStepper>
      <h3>Paginator</h3>
      <LuiPaginator v-model:first="first" :total-records="117" :rows="10" aria-label="Run pages" />
      <p>Runs {{ first + 1 }}–{{ Math.min(first + 10, 117) }} of 117</p>
    </section>
  </div>
</template>

<style scoped>
.navigation-gallery {
  display: grid;
  grid-template-columns: repeat(auto-fit, minmax(min(100%, 400px), 1fr));
  column-gap: 2rem;
}
section {
  min-width: 0;
}
h3 {
  font-size: var(--p-app-lg-font-size);
  margin: 1rem 0 0.25rem;
}
.label {
  display: inline-flex;
  align-items: center;
  gap: var(--p-button-gap);
}
p {
  text-align: center;
}
</style>
