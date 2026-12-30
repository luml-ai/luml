import type { Meta, StoryObj } from '@storybook/vue3-vite'
import { evaluateCell, notebookAssets, notebookCells } from '@/fixtures/notebook-cells'
import { currentLane, flowName, laneActivities, laneSteps, laneTree, pairedAgent } from '@/fixtures/notebook-page'
import { cellNotes, docAssets, docCells, rawDataLongCell } from '../fixtures'
import WorkspaceFlowPage from './WorkspaceFlowPage.vue'

const canvasCells = notebookCells.map((cell) => (cell.slug === 'raw_data' ? rawDataLongCell : cell))

const meta = {
  title: 'Proposals/UIP-007/WorkspaceFlowPage',
  component: WorkspaceFlowPage,
  args: {
    flowName,
    lane: currentLane,
    health: 'synced',
    steps: laneSteps,
    lanes: laneTree,
    assets: docAssets,
    cells: docCells,
    notes: cellNotes,
    activities: laneActivities,
    agents: pairedAgent,
  },
  parameters: {
    app: 'lumlflow',
    base: 'Pages/Lumlflow/WorkspaceFlowPage',
    frame: { width: 1440, height: 900 },
    canvas: {
      rows: [
        { label: 'Notebook', stories: ['Notebook', 'NotebookSelected'] },
        { label: 'Canvas', stories: ['Canvas', 'CanvasChain', 'CanvasAllConnections', 'CanvasResized'] },
        { label: 'Expanded cell', stories: ['Expanded'] },
      ],
    },
  },
} satisfies Meta<typeof WorkspaceFlowPage>

export default meta
type Story = StoryObj<typeof meta>

export const Notebook: Story = {
  name: 'notebook: one document, no cell selected',
}

export const NotebookSelected: Story = {
  name: 'notebook: cell selected, toolbar actions on',
  args: { selectedCellId: 'features' },
}

export const Canvas: Story = {
  name: 'canvas: no cell selected, no connections',
  args: { viewMode: 'canvas', assets: notebookAssets, cells: canvasCells, zoom: 0.22, centerOn: 'train_model' },
}

export const CanvasChain: Story = {
  name: 'canvas: cell selected, its whole chain',
  args: { viewMode: 'canvas', assets: notebookAssets, cells: canvasCells, selectedCellId: 'train_model', zoom: 0.22, centerOn: 'train_model' },
}

export const CanvasAllConnections: Story = {
  name: 'canvas: show all connections',
  args: {
    viewMode: 'canvas',
    assets: notebookAssets,
    cells: canvasCells,
    selectedCellId: 'train_model',
    showAllConnections: true,
    zoom: 0.22,
    centerOn: 'train_model',
  },
}

export const CanvasResized: Story = {
  name: 'canvas: a card made taller',
  args: {
    viewMode: 'canvas',
    assets: notebookAssets,
    cells: canvasCells,
    selectedCellId: 'raw_data',
    cardSizes: { raw_data: { width: 880, height: 980 } },
    zoom: 0.6,
    centerOn: 'raw_data',
  },
}

export const Expanded: Story = {
  name: 'expanded cell, half the screen',
  args: { viewMode: 'canvas', assets: notebookAssets, cells: canvasCells, selectedCellId: 'evaluate', expandedCell: evaluateCell, zoom: 0.22, centerOn: 'train_model' },
}
