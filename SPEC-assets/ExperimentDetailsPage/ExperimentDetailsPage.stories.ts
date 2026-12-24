import type { Meta, StoryObj } from '@storybook/vue3-vite'
import {
  rerunPanels,
  ttsCheckpoints,
  ttsExperiment,
  ttsLivePanels,
  ttsModelsInfo,
  ttsPanels,
  ttsRerunExperiment,
} from '../ExperimentPanels/sample'
import { ttsEvalsDataset } from '../EvalsDatasetsList/sample'
import ExperimentDetailsPage from './ExperimentDetailsPage.vue'

const meta = {
  title: 'Proposals/UIP-006/ExperimentDetailsPage',
  component: ExperimentDetailsPage,
  args: { experiment: ttsExperiment, modelsInfo: ttsModelsInfo, panels: ttsPanels() },
  parameters: {
    app: 'lumlflow',
    base: 'Pages/Lumlflow/ExperimentDetailsPage',
    frame: { width: 1440, height: 900 },
    canvas: {
      rows: [
        { label: 'Metrics tab', stories: ['MetricsPanels', 'MetricsFolded', 'MetricsArranged', 'MetricsEmpty'] },
        { label: 'Running, checkpoints, re-run', stories: ['MetricsLive', 'MetricsHeavyLogging', 'MetricsHeavyFinished', 'MetricsCheckpoints', 'MetricsRerun'] },
        { label: 'Evals tab', stories: ['EvalsMedia'] },
      ],
    },
  },
} satisfies Meta<typeof ExperimentDetailsPage>

export default meta
type Story = StoryObj<typeof meta>

export const MetricsPanels: Story = {
  name: 'Metrics: all panels',
  parameters: { frame: { width: 1440, height: 2960 } },
}

export const MetricsFolded: Story = {
  name: 'Metrics: media and distributions',
  args: {
    folded: ['train', 'val', 'activations', 'system'],
    panels: ttsPanels({ 'weights/encoder.embed': { openStep: 14 } }),
  },
  parameters: { frame: { width: 1440, height: 1560 } },
}

export const MetricsArranged: Story = {
  name: 'Metrics: arranged by hand',
  args: {
    folded: ['train', 'val', 'samples', 'weights', 'gradients', 'activations'],
    panels: ttsPanels({
      'val/loss': { pinned: true },
      'samples/mel_spectrogram': { pinned: true },
      'system/gpu_utilization': { hidden: true },
      'system/gpu_memory_gb': { hidden: true },
    }),
    hiddenOpen: true,
  },
}

export const MetricsLive: Story = {
  name: 'Metrics: run still going',
  args: {
    experiment: { ...ttsExperiment, status: 'active' },
    folded: ['val', 'weights', 'gradients', 'activations', 'system'],
    panels: ttsLivePanels(),
    lastStep: 400,
  },
  parameters: { frame: { width: 1440, height: 1340 } },
}

// product:PROP-005 B-64: a run of several days that logs every layer at every step.
export const MetricsHeavyLogging: Story = {
  name: 'Metrics: run still going, logging everything',
  args: {
    experiment: { ...ttsExperiment, status: 'active' },
    folded: ['val', 'samples', 'gradients', 'activations', 'system'],
    panels: ttsLivePanels(),
    lastStep: 400,
    heavyLogging: { layers: 212, sizeNow: '3.1 GB', perDay: '9 GB' },
  },
  parameters: { frame: { width: 1440, height: 1340 } },
}

// product:PROP-005 B-67: once the run is over there is no warning, only the size.
export const MetricsHeavyFinished: Story = {
  name: 'Metrics: finished heavy experiment',
  args: { folded: ['val', 'samples', 'gradients', 'activations', 'system'], loggedSize: '27 GB' },
  parameters: { frame: { width: 1440, height: 1340 } },
}

// product:PROP-005 B-58, B-62: the experiment has checkpoints; one was re-run from.
export const MetricsCheckpoints: Story = {
  name: 'Metrics: checkpoints',
  args: {
    folded: ['samples', 'weights', 'gradients', 'activations', 'system'],
    checkpoints: ttsCheckpoints,
    checkpointsOpen: true,
  },
  parameters: { frame: { width: 1440, height: 1100 } },
}

// product:PROP-005 B-59, B-61: the re-run is a new experiment with dense logging on.
export const MetricsRerun: Story = {
  name: 'Metrics: re-run from a checkpoint',
  args: {
    experiment: ttsRerunExperiment,
    modelsInfo: { [ttsExperiment.id]: { name: ttsRerunExperiment.name, color: 'var(--p-primary-color)' } },
    rerunOf: { name: ttsExperiment.name, step: 750 },
    folded: ['train', 'val', 'samples', 'weights', 'activations', 'system'],
    panels: rerunPanels(),
  },
}

export const MetricsEmpty: Story = { name: 'Metrics: nothing logged yet', args: { panels: [] } }

export const EvalsMedia: Story = {
  name: 'Evals: audio and image cells',
  args: { activeTab: 'evals', evalsDatasets: [ttsEvalsDataset] },
}
