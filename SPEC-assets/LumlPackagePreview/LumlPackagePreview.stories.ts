import type { Meta, StoryObj } from '@storybook/vue3-vite'
import { forecasterLuml } from '../../UIP-002-flow-file-viewer/WorkspacesPage/sample'
import { weightLayers, weightsGraph, WEIGHTS_RANGE } from '../ModelWeights/sample'
import LumlPackagePreview from './LumlPackagePreview.vue'

const ttsLuml = {
  kind: 'model' as const,
  manifestYaml: `variant: pyfunc
name: tts_ft_v2
version: null
description: Text-to-speech fine-tune on 6 hours of studio recordings.
producer_name: luml.ai
producer_version: 0.1.0
producer_tags:
- luml.ai::pytorch:v1
inputs:
- name: text
  content_type: NDJSON
  dtype: str
  tags: null
  shape:
  - batch`,
  contents: [
    { path: 'manifest.json', size: '1.2 KB' },
    { path: 'model/', folder: true },
    { path: 'model/weights.safetensors', size: '148 MB' },
    { path: 'env/requirements.txt', size: '312 B' },
  ],
}

const meta = {
  title: 'Proposals/UIP-006/LumlPackagePreview',
  component: LumlPackagePreview,
  args: { luml: ttsLuml, weights: { layers: weightLayers, range: WEIGHTS_RANGE, graph: weightsGraph } },
  parameters: { app: 'lumlflow', canvas: { width: 900 } },
} satisfies Meta<typeof LumlPackagePreview>

export default meta
type Story = StoryObj<typeof meta>

export const ModelWithWeights: Story = { name: '.luml model with layers' }

export const LayerOpen: Story = {
  name: 'histogram of one layer',
  args: { weights: { layers: weightLayers, range: WEIGHTS_RANGE, openLayer: 'decoder.proj.weight' } },
}

export const ModelGraphOpen: Story = {
  name: 'graph of the model',
  args: { weights: { layers: weightLayers, range: WEIGHTS_RANGE, graph: weightsGraph, view: 'Graph' } },
}

export const ModelWithoutLayers: Story = {
  name: '.luml model without layers',
  args: { luml: forecasterLuml, weights: undefined },
}
