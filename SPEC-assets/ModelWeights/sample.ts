// Sample layers of a saved text-to-speech model.
import type { ModelGraphData } from './ModelGraph.vue'
import type { WeightLayer } from './ModelWeights.vue'

const BINS = 28

function layer(name: string, shape: string, parameters: string, mean: number, std: number): WeightLayer {
  return {
    name,
    shape,
    parameters,
    mean,
    std,
    counts: Array.from({ length: BINS }, (_, bin) => {
      const value = -0.3 + ((bin + 0.5) / BINS) * 0.6 - mean
      return +Math.exp(-(value * value) / (2 * std * std)).toFixed(3)
    }),
  }
}

export const WEIGHTS_RANGE: [number, number] = [-0.3, 0.3]

export const weightLayers: WeightLayer[] = [
  layer('encoder.embed.weight', '148 × 256', '37.9K', 0.001, 0.112),
  layer('encoder.layers.0.attn.weight', '256 × 256', '65.5K', -0.002, 0.061),
  layer('encoder.layers.0.attn.bias', '256', '256', 0.014, 0.022),
  layer('decoder.prenet.weight', '256 × 80', '20.5K', 0.003, 0.084),
  layer('decoder.proj.weight', '80 × 256', '20.5K', -0.011, 0.047),
  layer('decoder.proj.bias', '80', '80', -0.062, 0.031),
]

/**
 * The graph of the same model as it opens: every top-level module folded into one node.
 * Each graph here is one state of the canvas, with fixed positions; the app lays the nodes
 * out and folds and opens modules.
 */
export const weightsGraph: ModelGraphData = {
  nodesTotal: 31,
  nodes: [
    { id: 'text', type: 'text', kind: 'io', position: { x: 0, y: 0 } },
    { id: 'encoder', type: 'TextEncoder', kind: 'module', module: 'encoder', position: { x: 0, y: 60 } },
    { id: 'decoder', type: 'MelDecoder', kind: 'module', module: 'decoder', position: { x: 0, y: 145 } },
    { id: 'mel', type: 'mel', kind: 'io', position: { x: 0, y: 230 } },
  ],
  edges: [
    { from: 'text', to: 'encoder', shape: [1, 128] },
    { from: 'encoder', to: 'decoder', shape: [1, 128, 256] },
    { from: 'decoder', to: 'mel', shape: [1, 640, 80] },
  ],
}

/** The encoder opened in place: its layers, and its six equal blocks as one stack. */
export const weightsGraphModuleOpen: ModelGraphData = {
  nodesTotal: 31,
  nodes: [
    { id: 'text', type: 'text', kind: 'io', position: { x: 0, y: 0 } },
    {
      id: 'encoder',
      type: 'TextEncoder',
      kind: 'group',
      module: 'encoder',
      size: { width: 248, height: 296 },
      position: { x: -24, y: 60 },
    },
    { id: 'encoder.embed', type: 'Embedding', kind: 'layer', module: 'encoder.embed', position: { x: 0, y: 104 } },
    {
      id: 'encoder.layers',
      type: 'EncoderLayer',
      kind: 'stack',
      module: 'encoder.layers',
      count: 6,
      position: { x: 0, y: 189 },
    },
    { id: 'encoder.norm', type: 'LayerNorm', kind: 'layer', module: 'encoder.norm', position: { x: 0, y: 282 } },
    { id: 'decoder', type: 'MelDecoder', kind: 'module', module: 'decoder', position: { x: 0, y: 388 } },
    { id: 'mel', type: 'mel', kind: 'io', position: { x: 0, y: 473 } },
  ],
  edges: [
    { from: 'text', to: 'encoder.embed', shape: [1, 128] },
    { from: 'encoder.embed', to: 'encoder.layers', shape: [1, 128, 256] },
    { from: 'encoder.layers', to: 'encoder.norm', shape: [1, 128, 256] },
    { from: 'encoder.norm', to: 'decoder', shape: [1, 128, 256] },
    { from: 'decoder', to: 'mel', shape: [1, 640, 80] },
  ],
}

/**
 * After a search for `layers.0.attn`: the path to the match is opened (the encoder, its
 * stack, the first block) and the canvas is centered on the match.
 */
export const weightsGraphFound: ModelGraphData = {
  nodesTotal: 31,
  nodes: [
    { id: 'text', type: 'text', kind: 'io', position: { x: 0, y: 0 } },
    {
      id: 'encoder',
      type: 'TextEncoder',
      kind: 'group',
      module: 'encoder',
      size: { width: 436, height: 964 },
      position: { x: -48, y: 60 },
    },
    { id: 'encoder.embed', type: 'Embedding', kind: 'layer', module: 'encoder.embed', position: { x: 0, y: 104 } },
    {
      id: 'encoder.layers.0',
      type: 'EncoderLayer',
      kind: 'group',
      module: 'encoder.layers.0',
      size: { width: 388, height: 316 },
      position: { x: -24, y: 189 },
    },
    {
      id: 'encoder.layers.0.attn',
      type: 'MultiheadAttention',
      // It has a child module, so it opens too: inside are the operations it runs.
      kind: 'module',
      module: 'encoder.layers.0.attn',
      position: { x: 140, y: 233 },
    },
    { id: 'add_1', type: 'add', kind: 'op', scope: 'encoder.layers.0', position: { x: 0, y: 318 } },
    {
      id: 'encoder.layers.0.ff',
      type: 'Linear',
      kind: 'layer',
      module: 'encoder.layers.0.ff',
      position: { x: 140, y: 373 },
    },
    { id: 'add_2', type: 'add', kind: 'op', scope: 'encoder.layers.0', position: { x: 0, y: 458 } },
    ...[1, 2, 3, 4, 5].map((index) => ({
      id: `encoder.layers.${index}`,
      type: 'EncoderLayer',
      kind: 'module' as const,
      module: `encoder.layers.${index}`,
      position: { x: 0, y: 440 + index * 85 },
    })),
    { id: 'encoder.norm', type: 'LayerNorm', kind: 'layer', module: 'encoder.norm', position: { x: 0, y: 950 } },
    { id: 'decoder', type: 'MelDecoder', kind: 'module', module: 'decoder', position: { x: 0, y: 1056 } },
    { id: 'mel', type: 'mel', kind: 'io', position: { x: 0, y: 1141 } },
  ],
  edges: [
    { from: 'text', to: 'encoder.embed' },
    { from: 'encoder.embed', to: 'encoder.layers.0.attn' },
    { from: 'encoder.embed', to: 'add_1' },
    { from: 'encoder.layers.0.attn', to: 'add_1' },
    { from: 'add_1', to: 'encoder.layers.0.ff' },
    { from: 'add_1', to: 'add_2' },
    { from: 'encoder.layers.0.ff', to: 'add_2' },
    { from: 'add_2', to: 'encoder.layers.1' },
    { from: 'encoder.layers.1', to: 'encoder.layers.2' },
    { from: 'encoder.layers.2', to: 'encoder.layers.3' },
    { from: 'encoder.layers.3', to: 'encoder.layers.4' },
    { from: 'encoder.layers.4', to: 'encoder.layers.5' },
    { from: 'encoder.layers.5', to: 'encoder.norm' },
    { from: 'encoder.norm', to: 'decoder' },
    { from: 'decoder', to: 'mel' },
  ],
}

/** A language model with 96 equal blocks: 1,540 nodes when everything is opened. */
export const largeLayers: WeightLayer[] = [
  layer('norm.weight', '4096', '4.1K', 0.002, 0.041),
  layer('head.weight', '50257 × 4096', '205.9M', -0.001, 0.058),
]

export const largeGraph: ModelGraphData = {
  nodesTotal: 1540,
  nodes: [
    { id: 'tokens', type: 'tokens', kind: 'io', position: { x: 0, y: 0 } },
    { id: 'embed', type: 'Embeddings', kind: 'module', module: 'embed', position: { x: 0, y: 60 } },
    { id: 'blocks', type: 'TransformerBlock', kind: 'stack', module: 'blocks', count: 96, position: { x: 0, y: 145 } },
    { id: 'norm', type: 'LayerNorm', kind: 'layer', module: 'norm', position: { x: 0, y: 238 } },
    { id: 'head', type: 'Linear', kind: 'layer', module: 'head', position: { x: 0, y: 323 } },
    { id: 'logits', type: 'logits', kind: 'io', position: { x: 0, y: 408 } },
  ],
  edges: [
    { from: 'tokens', to: 'embed' },
    { from: 'embed', to: 'blocks' },
    { from: 'blocks', to: 'norm' },
    { from: 'norm', to: 'head' },
    { from: 'head', to: 'logits' },
  ],
}
