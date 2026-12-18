import type { Meta, StoryObj } from '@storybook/vue3-vite'
import ModelWeights from './ModelWeights.vue'
import { weightLayers, WEIGHTS_RANGE } from './sample'

const meta = {
  title: 'Proposals/UIP-006/ModelWeights',
  component: ModelWeights,
  args: { range: WEIGHTS_RANGE, layers: weightLayers },
  parameters: { app: 'lumlflow', canvas: { width: 900 } },
} satisfies Meta<typeof ModelWeights>

export default meta
type Story = StoryObj<typeof meta>

export const Layers: Story = { name: 'layers of a saved model' }

export const LayerOpen: Story = { name: 'histogram of one layer', args: { openLayer: 'decoder.proj.weight' } }
