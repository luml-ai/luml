import type { Meta, StoryObj } from '@storybook/vue3-vite'
import ExperimentPanels from './ExperimentPanels.vue'
import { longRunPanels, MEDIA_STEPS, rerunPanels, ttsCheckpoints, ttsComparedInfo, ttsComparedPanels, ttsModelsInfo, ttsPanels } from './sample'

const CHARTS_ONLY = ['samples', 'weights', 'gradients', 'activations', 'system']
const MEDIA_ONLY = ['train', 'val', 'weights', 'gradients', 'activations', 'system']
const DISTRIBUTIONS_ONLY = ['train', 'val', 'samples', 'activations', 'system']

const meta = {
  title: 'Proposals/UIP-006/ExperimentPanels',
  component: ExperimentPanels,
  args: { panels: ttsPanels(), modelsInfo: ttsModelsInfo, groupName: 'tts' },
  parameters: {
    app: 'lumlflow',
    base: 'Blocks/DynamicMetrics',
    canvas: {
      width: 1280,
      rows: [
        { label: 'Sections', stories: ['Sections', 'SectionsFolded', 'SectionShowMore', 'SearchResult', 'SearchHidden', 'NoMatch'] },
        { label: 'Media panels', stories: ['MediaStep', 'MediaGrid', 'MediaCompare', 'MediaCompareEmpty', 'MediaPreviewOpen', 'Video'] },
        { label: 'Distribution panels', stories: ['Distributions', 'DistributionStepOpen', 'DistributionLongRun', 'DistributionOutliers', 'DistributionFullRange'],
        },
        {
          label: 'Reading charts',
          stories: ['Smoothed', 'LogScale', 'TimeAxis', 'TimeAxisNoTime', 'CombinedMetrics', 'AddMetricOpen', 'ComparedCombined'],
        },
        { label: 'Arranging by hand', stories: ['PanelMenuOpen', 'Arranged', 'HiddenListOpen', 'ResetConfirmOpen'] },
        { label: 'Loading and errors', stories: ['PanelStates'] },
        { label: 'Checkpoints', stories: ['Checkpoints', 'DistributionRerun'] },
        { label: 'Several experiments', stories: ['Compared'] },
      ],
    },
  },
} satisfies Meta<typeof ExperimentPanels>

export default meta
type Story = StoryObj<typeof meta>

export const Sections: Story = { name: 'sections by name prefix' }

export const SectionsFolded: Story = {
  name: 'sections folded',
  args: { folded: CHARTS_ONLY },
}

export const SectionShowMore: Story = {
  name: 'section with more panels than one load',
  args: { folded: ['train', 'val', 'samples', 'gradients', 'activations', 'system'], more: { weights: 118 } },
}

export const SearchResult: Story = { name: 'search', args: { query: 'decoder' } }

export const SearchHidden: Story = {
  name: 'search finds a hidden panel',
  args: { query: 'gpu', panels: ttsPanels({ 'system/gpu_memory_gb': { hidden: true } }) },
}

export const NoMatch: Story = { name: 'search, nothing found', args: { query: 'attention' } }

export const MediaStep: Story = { name: 'media: one step with slider', args: { folded: MEDIA_ONLY } }

export const MediaGrid: Story = {
  name: 'media: grid of steps',
  args: {
    folded: MEDIA_ONLY,
    panels: ttsPanels({
      'samples/audio': { view: 'grid' },
      'samples/mel_spectrogram': { view: 'grid' },
    }),
  },
}

export const MediaCompare: Story = {
  name: 'media: compare picked items',
  args: {
    folded: MEDIA_ONLY,
    panels: ttsPanels({
      'samples/audio': {
        view: 'compare',
        picked: [
          { item: 0, step: 1 },
          { item: 0, step: 5 },
        ],
      },
      'samples/mel_spectrogram': {
        view: 'compare',
        picked: [
          { item: 0, step: 1 },
          { item: 0, step: 3 },
          { item: 0, step: 5 },
        ],
      },
    }),
  },
}

export const MediaCompareEmpty: Story = {
  name: 'media: compare, nothing picked yet',
  args: {
    folded: MEDIA_ONLY,
    panels: ttsPanels({ 'samples/audio': { hidden: true }, 'samples/mel_spectrogram': { view: 'compare', picked: [] } }),
  },
}

export const MediaPreviewOpen: Story = {
  name: 'media: image preview open',
  args: { folded: MEDIA_ONLY, panels: ttsPanels({ 'samples/mel_spectrogram': { previewItem: 1 } }) },
  parameters: { frame: { width: 1440, height: 900 } },
}

export const Video: Story = {
  name: 'media: video',
  args: {
    modelsInfo: ttsModelsInfo,
    panels: [
      {
        kind: 'video',
        name: 'samples/lip_sync',
        steps: MEDIA_STEPS,
        step: 4,
        items: [
          { modelId: '3b9e51c07a2d48f6', label: 'sentence_01', frames: [] },
          { modelId: '3b9e51c07a2d48f6', label: 'sentence_02', frames: [] },
        ],
      },
    ],
  },
}

export const Distributions: Story = { name: 'distributions: heatmap over steps', args: { folded: DISTRIBUTIONS_ONLY } }

export const DistributionStepOpen: Story = {
  name: 'distributions: histogram of one step',
  args: {
    folded: DISTRIBUTIONS_ONLY,
    panels: ttsPanels({ 'weights/encoder.embed': { openStep: 14 }, 'gradients/encoder.embed': { openStep: 3 } }),
  },
}

// product:PROP-005 B-60: more logged steps than the heatmap has room for.
export const DistributionLongRun: Story = {
  name: 'distributions: long run, every 20th logged step shown',
  args: { folded: [...DISTRIBUTIONS_ONLY, 'gradients'], panels: longRunPanels(30) },
}

// product:PROP-005 B-58, B-59: the main case, dense logging on a short range before a failure.
export const DistributionRerun: Story = {
  name: 're-run from the checkpoint of step 750, every step logged before the failure',
  args: { folded: [...DISTRIBUTIONS_ONLY, 'weights'], panels: rerunPanels() },
}

// product:PROP-005 B-52 – B-54: tiny values, values far from the rest, NaN.
const OUTSIDE = { share: 0.0004, min: -0.0041, max: 0.0073, steps: [9, 10, 11, 12] }
const ODD_GRADIENTS = ['train', 'val', 'samples', 'weights', 'activations', 'system']

export const DistributionOutliers: Story = {
  name: 'distributions: tiny values, outliers, NaN',
  args: {
    folded: ODD_GRADIENTS,
    panels: ttsPanels({
      'gradients/encoder.embed': { outside: OUTSIDE },
      'gradients/decoder.proj': { nanSteps: [16, 17, 18, 19, 20] },
    }),
  },
}

export const DistributionFullRange: Story = {
  name: 'distributions: full range shown',
  args: {
    folded: ODD_GRADIENTS,
    panels: ttsPanels({ 'gradients/encoder.embed': { outside: OUTSIDE, fullRange: true }, 'gradients/decoder.proj': { hidden: true } }),
  },
}

// product:PROP-005 B-58, B-62: marks on the charts and the list in the toolbar.
export const Checkpoints: Story = {
  name: 'checkpoints: marks on charts and the list',
  args: { folded: CHARTS_ONLY, checkpoints: ttsCheckpoints, checkpointsOpen: true },
}

export const Smoothed: Story = {
  name: 'charts: smoothing',
  args: { folded: CHARTS_ONLY, chart: { smoothing: 0.6, xAxis: 'step' } },
}

export const LogScale: Story = {
  name: 'charts: log scale',
  args: {
    folded: ['val', ...CHARTS_ONLY],
    panels: ttsPanels({ 'train/loss': { logScale: true }, 'train/mel_loss': { logScale: true, menuOpen: true } }),
  },
}

export const TimeAxis: Story = {
  name: 'charts: time from start',
  args: {
    folded: CHARTS_ONLY,
    modelsInfo: ttsComparedInfo,
    groupName: undefined,
    panels: ttsComparedPanels(),
    chart: { smoothing: 0, xAxis: 'time' },
  },
}

export const TimeAxisNoTime: Story = {
  name: 'charts: time from start, metric without time',
  args: {
    folded: ['val', ...CHARTS_ONLY],
    panels: ttsPanels({ 'train/mel_loss': { noTime: true } }),
    chart: { smoothing: 0, xAxis: 'time' },
  },
}

export const CombinedMetrics: Story = {
  name: 'charts: two metrics on one chart',
  args: { folded: CHARTS_ONLY, panels: ttsPanels({ 'train/loss': { add: ['val/loss'] } }) },
}

export const AddMetricOpen: Story = {
  name: 'charts: add metric',
  args: {
    folded: ['val', ...CHARTS_ONLY],
    panels: ttsPanels({ 'train/loss': { add: ['val/loss'], addOpen: true } }),
  },
}

export const ComparedCombined: Story = {
  name: 'charts: two metrics, two experiments',
  args: {
    folded: ['val', ...CHARTS_ONLY],
    modelsInfo: ttsComparedInfo,
    groupName: undefined,
    panels: ttsComparedPanels({ 'train/loss': { add: ['val/loss'], wide: true }, 'train/mel_loss': { hidden: true } }),
  },
}

export const PanelMenuOpen: Story = {
  name: 'panel menu',
  args: { folded: ['val', ...CHARTS_ONLY], panels: ttsPanels({ 'train/loss': { menuOpen: true } }) },
}

const arranged = {
  'val/loss': { pinned: true },
  'samples/mel_spectrogram': { pinned: true },
  'gradients/decoder.proj': { wide: true },
  'system/gpu_utilization': { hidden: true },
  'system/gpu_memory_gb': { hidden: true },
}

export const Arranged: Story = {
  name: 'pinned, full width, hidden',
  args: { folded: ['train', 'val', 'samples', 'weights', 'activations'], panels: ttsPanels(arranged) },
}

export const HiddenListOpen: Story = {
  name: 'hidden panels list',
  args: {
    folded: ['train', 'val', 'samples', 'weights', 'gradients', 'activations'],
    panels: ttsPanels(arranged),
    hiddenOpen: true,
  },
}

export const ResetConfirmOpen: Story = {
  name: 'reset layout, confirmation',
  args: {
    folded: ['train', 'val', 'samples', 'weights', 'gradients', 'activations'],
    panels: ttsPanels(arranged),
    resetConfirmOpen: true,
  },
  parameters: { frame: { width: 1280, height: 720 } },
}

export const PanelStates: Story = {
  name: 'averaged data, failed read, loading, failed',
  args: {
    folded: ['weights', 'activations', 'system'],
    panels: ttsPanels({
      'train/loss': { aggregationSteps: 100 },
      'train/mel_loss': { aggregationSteps: 100, error: 'The request timed out.' },
      'val/loss': { status: 'loading' },
      'val/mos_pred': { status: 'failed' },
      'samples/audio': { status: 'loading' },
      'samples/mel_spectrogram': { status: 'failed' },
      'gradients/encoder.embed': { status: 'loading' },
      'gradients/decoder.proj': { status: 'failed' },
    }),
  },
}

// product:PROP-005 B-41: experiments of different groups come in the automatic order.
export const Compared: Story = {
  name: 'two experiments',
  args: {
    modelsInfo: ttsComparedInfo,
    groupName: undefined,
    folded: ['activations', 'system'],
    panels: ttsComparedPanels({
      'samples/mel_spectrogram': { view: 'grid' },
      'gradients/encoder.embed': { openStep: 3 },
    }),
  },
}
