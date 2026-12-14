import type { Meta, StoryObj } from '@storybook/vue3-vite'
import EvalsDatasetsList from './EvalsDatasetsList.vue'
import {
  imagePreview,
  lipSyncEvalsDataset,
  ttsComparedEvalsDataset,
  ttsComparedInfo,
  ttsEvalsDataset,
  ttsModelsInfo,
  videoPreview,
} from './sample'

const meta = {
  title: 'Proposals/UIP-006/EvalsDatasetsList',
  component: EvalsDatasetsList,
  args: { datasets: [ttsEvalsDataset], modelsInfo: ttsModelsInfo },
  parameters: {
    base: 'Blocks/EvalsDatasetsList',
    canvas: {
      rows: [
        { label: 'Cells', stories: ['MediaCells', 'VideoCells', 'Comparison'] },
        { label: 'Preview', stories: ['ImagePreviewOpen', 'VideoPreviewOpen'] },
      ],
    },
  },
} satisfies Meta<typeof EvalsDatasetsList>

export default meta
type Story = StoryObj<typeof meta>

export const MediaCells: Story = { name: 'audio and image cells' }

export const Comparison: Story = {
  name: 'two experiments',
  args: { datasets: [ttsComparedEvalsDataset], modelsInfo: ttsComparedInfo },
}

export const VideoCells: Story = { name: 'video cells', args: { datasets: [lipSyncEvalsDataset] } }

export const ImagePreviewOpen: Story = {
  name: 'image preview open',
  args: { preview: imagePreview },
  parameters: { frame: { width: 1440, height: 900 } },
}

export const VideoPreviewOpen: Story = {
  name: 'video preview open',
  args: { datasets: [lipSyncEvalsDataset], preview: videoPreview },
  parameters: { frame: { width: 1440, height: 900 } },
}
