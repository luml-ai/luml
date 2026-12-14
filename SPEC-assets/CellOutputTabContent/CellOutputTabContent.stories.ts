import type { Meta, StoryObj } from '@storybook/vue3-vite'
import { distributionPanel, mediaPanel, ttsModelsInfo } from '../ExperimentPanels/sample'
import CellOutputTabContent from './CellOutputTabContent.vue'

const meta = {
  title: 'Proposals/UIP-006/CellOutputTabContent',
  component: CellOutputTabContent,
  args: {
    content: { status: 'ready', blocks: [], truncated: false },
    modelsInfo: ttsModelsInfo,
    panels: [mediaPanel('samples/mel_spectrogram')],
  },
  parameters: { app: 'lumlflow', base: 'Components/CellOutputTabContent', canvas: { width: 600 } },
} satisfies Meta<typeof CellOutputTabContent>

export default meta
type Story = StoryObj<typeof meta>

export const Images: Story = { name: 'images per step' }

export const ImagesGrid: Story = {
  name: 'images, grid of steps',
  args: { panels: [{ ...mediaPanel('samples/mel_spectrogram'), view: 'grid' }] },
}

export const Audio: Story = { name: 'audio per step', args: { panels: [mediaPanel('samples/audio')] } }

export const Distribution: Story = {
  name: 'distribution with a step open',
  args: { panels: [{ ...distributionPanel('weights/encoder.embed'), openStep: 14 }] },
}

export const DistributionMenuOpen: Story = {
  name: 'distribution, export menu',
  args: { panels: [{ ...distributionPanel('weights/encoder.embed'), menuOpen: true }] },
}

export const ExperimentDeleted: Story = { name: 'experiment deleted', args: { unavailable: true } }

export const WithKeyValue: Story = {
  name: 'next to other blocks',
  args: {
    content: {
      status: 'ready',
      truncated: false,
      blocks: [
        { block: 'markdown', text: '**Scores**' },
        { block: 'kv', entries: { checkpoint: 'step_1000.pt', mos_pred: 4.21, val_loss: 0.402 } },
      ],
    },
    panels: [mediaPanel('samples/audio')],
  },
}
