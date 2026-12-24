import type { Meta, StoryObj } from '@storybook/vue3-vite'
import { ttsComparedInfo, ttsComparedPanels, ttsComparedParams } from '../ExperimentPanels/sample'
import { ttsComparedEvalsDataset } from '../EvalsDatasetsList/sample'
import ExperimentsComparison from './ExperimentsComparison.vue'

const meta = {
  title: 'Proposals/UIP-006/ExperimentsComparison',
  component: ExperimentsComparison,
  args: {
    modelsInfo: ttsComparedInfo,
    staticParams: ttsComparedParams,
    folded: ['train', 'weights', 'activations', 'system'],
    panels: ttsComparedPanels({
      'samples/mel_spectrogram': { view: 'grid' },
      'gradients/encoder.embed': { openStep: 3 },
    }),
    evalsDatasets: [ttsComparedEvalsDataset],
  },
  parameters: {
    app: 'lumlflow',
    base: 'Pages/Lumlflow/ExperimentsComparison',
    frame: { width: 1440, height: 3060 },
  },
} satisfies Meta<typeof ExperimentsComparison>

export default meta
type Story = StoryObj<typeof meta>

export const Comparison: Story = { name: 'experiments of different groups: automatic order' }

export const SameGroup: Story = {
  name: 'experiments of one group: its layout',
  args: {
    groupName: 'tts',
    folded: ['train', 'weights', 'gradients', 'activations', 'system'],
    panels: ttsComparedPanels({
      'val/mos_pred': { pinned: true },
      'samples/mel_spectrogram': { view: 'grid', wide: true },
      'samples/audio': { hidden: true },
    }),
  },
  parameters: { frame: { width: 1440, height: 2720 } },
}
