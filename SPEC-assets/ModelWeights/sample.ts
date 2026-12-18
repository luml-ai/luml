// Sample layers of a saved text-to-speech model.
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
