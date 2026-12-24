<template>
  <MainTemplate>
    <div class="details-page">
      <DetailsBreadcrumbs :group-name="experiment.group_name" :experiment-name="experiment.name" />
      <div class="title-row">
        <RefreshButton v-if="experiment.status === 'active'" />
        <h1 class="title">Test experiment</h1>
        <!-- product:PROP-005 B-22: the panels of a run that is still going fill up on their own. -->
        <template v-if="experiment.status === 'active'">
          <Tag value="Running" severity="info" />
          <span v-if="lastStep !== undefined" class="live-note">Step {{ lastStep }} · panels update as new steps arrive</span>
        </template>
        <!-- product:PROP-005 B-67: a finished experiment shows its size as a plain line, no warning. -->
        <span v-else-if="loggedSize" class="live-note">{{ loggedSize }} logged</span>
      </div>
      <!-- product:PROP-005 B-61: a re-run from a checkpoint is an experiment of its own, linked to the first. -->
      <p v-if="rerunOf" class="rerun-note">
        <Flag :size="14" />
        Re-run of <a href="#" class="rerun-link">{{ rerunOf.name }}</a> from its checkpoint at step
        {{ rerunOf.step.toLocaleString('en-US') }}
      </p>
      <DetailsTabs class="tabs" :active-tab="activeTab" />
      <!-- product:PROP-005 B-64: a long run that logs everything gets a warning; logging goes on. -->
      <Message v-if="heavyLogging && experiment.status === 'active' && activeTab === 'metrics'" severity="warn" class="heavy-warning">
        <div class="heavy-text">
          <span class="heavy-title">This experiment is growing by about {{ heavyLogging.perDay }} a day</span>
          <span>
            Distributions are logged at every step for {{ heavyLogging.layers }} layers; they take
            {{ heavyLogging.sizeNow }} so far. Log them every N steps, or only for the layers you need, to keep the
            experiment small.
          </span>
        </div>
        <Button label="How to log less" variant="text" size="small" class="heavy-link" />
      </Message>
      <EvalsDatasetsList
        v-if="activeTab === 'evals'"
        :datasets="evalsDatasets"
        :models-info="modelsInfo"
        empty-message="No evals found in this experiment"
      />
      <ExperimentPanels
        v-else-if="panels.length"
        :panels="panels"
        :models-info="modelsInfo"
        :folded="folded"
        :query="query"
        :hidden-open="hiddenOpen"
        :group-name="experiment.group_name"
        :own-layout="ownLayout"
          :rerun-of="rerunOf"
        :checkpoints="checkpoints"
        :checkpoints-open="checkpointsOpen"
      />
      <div v-else class="empty-message">
        <span>No metrics found in this experiment</span>
        <span class="empty-hint">
          Numbers, images, audio, video and distributions logged per step show up here as panels.
        </span>
        <Button label="How to log them" variant="text" size="small">
          <template #icon>
            <BookOpen :size="14" />
          </template>
        </Button>
      </div>
    </div>
  </MainTemplate>
</template>

<script setup lang="ts">
// Fork of pages/lumlflow/ExperimentDetailsPage: only the Metrics and Evals tabs change, so
// only those two are drawn here.
import { BookOpen, Flag } from 'lucide-vue-next'
import { Button, Message, Tag } from '@/ui'
import DetailsBreadcrumbs from '@/blocks/ExperimentDetailsPage/DetailsBreadcrumbs.vue'
import DetailsTabs from '@/blocks/ExperimentDetailsPage/DetailsTabs.vue'
import RefreshButton from '@/blocks/ExperimentDetailsPage/RefreshButton.vue'
import type { ExperimentDetails } from '@/blocks/ExperimentDetailsPage/details'
import type { ModelsInfo } from '@/blocks/DynamicMetrics/DynamicMetrics.vue'
import MainTemplate from '@/pages/lumlflow/HomePage/MainTemplate.vue'
import type { EvalsDatasetData } from '@/blocks/EvalsDatasetsList/evals'
import EvalsDatasetsList from '../EvalsDatasetsList/EvalsDatasetsList.vue'
import ExperimentPanels from '../ExperimentPanels/ExperimentPanels.vue'
import type { Checkpoint, Panel } from '../ExperimentPanels/panels'

type Props = {
  experiment: ExperimentDetails
  modelsInfo: ModelsInfo
  panels: Panel[]
  activeTab?: 'metrics' | 'evals'
  evalsDatasets?: EvalsDatasetData[]
  folded?: string[]
  query?: string
  hiddenOpen?: boolean
  /** The last step a run that is still going has logged. */
  lastStep?: number
  /** The checkpoints the experiment has; passed to `ExperimentPanels`. */
  checkpoints?: Checkpoint[]
  checkpointsOpen?: boolean
  /** Whether the experiment has its own layout instead of its group's. */
  ownLayout?: boolean
  /** Set on a re-run: the experiment and the checkpoint step it continues from. */
  rerunOf?: { name: string; step: number }
  /** Set when the run logs so much that the experiment will be very heavy (product:PROP-005 B-64). */
  heavyLogging?: { layers: number; sizeNow: string; perDay: string }
  /** The size of everything the experiment logged, shown once the run is over (product:PROP-005 B-67). */
  loggedSize?: string
}

withDefaults(defineProps<Props>(), {
  activeTab: 'metrics',
  evalsDatasets: () => [],
  folded: undefined,
  query: undefined,
  hiddenOpen: false,
  lastStep: undefined,
  checkpoints: () => [],
  checkpointsOpen: false,
  ownLayout: false,
  rerunOf: undefined,
  heavyLogging: undefined,
  loggedSize: undefined,
})
</script>

<style scoped>
.details-page {
  display: flex;
  flex-direction: column;
  flex: 1 1 0%;
}

.title-row {
  display: flex;
  gap: 0.5rem;
  align-items: center;
}

.title {
  font-size: 1.5rem;
  line-height: 2rem;
  font-weight: 500;
  padding-top: 0.5rem;
  margin-bottom: 0.5rem;
}

.tabs {
  margin-bottom: 1rem;
}

.empty-message {
  font-size: 16px;
  color: var(--p-form-field-float-label-color);
  text-align: center;
  padding: 20px;
  flex: 1 1 auto;
  display: flex;
  flex-direction: column;
  gap: 8px;
  align-items: center;
  justify-content: center;
}

.empty-hint {
  font-size: 14px;
}

/* The message draws its frame as an outline, outside its box; the page's scroll area
   starts at the same edge and would cut it off, so leave it 1px of room. */
.heavy-warning {
  margin: 1px 1px 1rem;
}

.heavy-text {
  display: flex;
  flex-direction: column;
  gap: 2px;
  font-size: 14px;
}

.heavy-title {
  font-weight: 500;
}

.heavy-link {
  flex-shrink: 0;
  margin-left: 12px;
}

.rerun-note {
  display: flex;
  align-items: center;
  gap: 6px;
  margin-bottom: 0.5rem;
  font-size: 14px;
  color: var(--p-text-muted-color);
}

.rerun-link {
  color: var(--p-primary-color);
}

.live-note {
  font-size: 14px;
  color: var(--p-text-muted-color);
}
</style>
