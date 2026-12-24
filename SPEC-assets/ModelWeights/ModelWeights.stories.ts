import type { Meta, StoryObj } from '@storybook/vue3-vite'
import ModelWeights from './ModelWeights.vue'
import {
  largeGraph,
  largeLayers,
  weightLayers,
  weightsGraph,
  weightsGraphFound,
  weightsGraphModuleOpen,
  WEIGHTS_RANGE,
} from './sample'

const meta = {
  title: 'Proposals/UIP-006/ModelWeights',
  component: ModelWeights,
  args: { range: WEIGHTS_RANGE, layers: weightLayers, graph: weightsGraph },
  parameters: {
    app: 'lumlflow',
    canvas: {
      width: 900,
      rows: [
        { label: 'Layers', stories: ['Layers', 'LayerOpen'] },
        { label: 'Graph', stories: ['Graph', 'GraphModuleSelected', 'GraphModuleOpen', 'GraphEdgeHovered'] },
        { label: 'Search', stories: ['GraphLayerFound', 'GraphSeveralFound', 'GraphNothingFound'] },
        { label: 'Limits', stories: ['GraphLargeModel', 'NoGraph'] },
      ],
    },
  },
} satisfies Meta<typeof ModelWeights>

export default meta
type Story = StoryObj<typeof meta>

export const Layers: Story = { name: 'layers of a saved model' }

export const LayerOpen: Story = { name: 'histogram of one layer', args: { openLayer: 'decoder.proj.weight' } }

export const Graph: Story = { name: 'graph of the model, folded', args: { view: 'Graph' } }

export const GraphModuleSelected: Story = {
  name: 'a folded module picked',
  args: { view: 'Graph', selectedNode: 'encoder' },
}

export const GraphModuleOpen: Story = {
  name: 'a module opened, with a stack',
  args: { view: 'Graph', graph: weightsGraphModuleOpen },
}

export const GraphEdgeHovered: Story = {
  name: 'the pointer on an edge',
  args: { view: 'Graph', graph: weightsGraphModuleOpen, hoveredEdge: 'encoder.norm-decoder' },
}

export const GraphLayerFound: Story = {
  name: 'a layer found by search',
  args: {
    view: 'Graph',
    graph: weightsGraphFound,
    query: 'layers.0.attn',
    selectedNode: 'encoder.layers.0.attn',
  },
}

export const GraphSeveralFound: Story = {
  name: 'several layers found by search',
  args: {
    view: 'Graph',
    graph: weightsGraphFound,
    query: 'attn',
    matches: { at: 1, total: 6 },
    selectedNode: 'encoder.layers.0.attn',
  },
}

export const GraphNothingFound: Story = {
  name: 'search without a match',
  args: { view: 'Graph', query: 'conv', matches: { at: 0, total: 0 } },
}

export const GraphLargeModel: Story = {
  name: 'a model too large to expand',
  args: { view: 'Graph', layers: largeLayers, graph: largeGraph },
}

export const NoGraph: Story = { name: 'model saved without a graph', args: { view: 'Graph', graph: undefined } }
