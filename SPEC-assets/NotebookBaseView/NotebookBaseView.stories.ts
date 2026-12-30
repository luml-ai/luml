import type { Meta, StoryObj } from '@storybook/vue3-vite'
import { runningLive } from '@/fixtures/notebook-cells'
import { cellNotes, docAssets, docCells, rawDataDraft } from '../fixtures'
import NotebookBaseView from './NotebookBaseView.vue'

const meta = {
  title: 'Proposals/UIP-007/NotebookBaseView',
  component: NotebookBaseView,
  args: { cells: docCells, assets: docAssets, notes: cellNotes, height: '820px' },
  parameters: { app: 'lumlflow', base: 'Blocks/NotebookBaseView', canvas: { width: 1060 } },
} satisfies Meta<typeof NotebookBaseView>

export default meta
type Story = StoryObj<typeof meta>

export const Document: Story = {
  name: 'one document, no cell selected',
}

export const Selected: Story = {
  name: 'cell selected',
  args: { selectedCellId: 'features' },
}

export const Running: Story = {
  name: 'cell running',
  args: { selectedCellId: 'train_model', liveStates: { train_model: runningLive } },
}

export const Unsaved: Story = {
  name: 'code changed, not saved',
  args: { selectedCellId: 'raw_data', drafts: { raw_data: rawDataDraft } },
}
