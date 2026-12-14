// Sample data: a text-to-speech fine-tune that logs audio, mel spectrograms, weight and
// gradient distributions and system metrics (product:PROP-005).
import type { ModelsInfo } from '@/blocks/DynamicMetrics/DynamicMetrics.vue'
import type { ExperimentDetails } from '@/blocks/ExperimentDetailsPage/details'
import type { ModelStaticParams } from '@/blocks/ExperimentSnapshot/StaticParametersMultiple.vue'
import type { ChartPanel, Checkpoint, DistributionPanel, MediaItem, MediaPanel, Panel } from './panels'

export const ttsExperiment: ExperimentDetails = {
  id: '3b9e51c07a2d48f6',
  name: 'tts-ft-v2',
  group_name: 'tts',
  status: 'completed',
  created_at: '2026/11/28 09:14:40',
  description: 'Fine-tune of the base voice on 6 hours of studio recordings',
  tags: ['fine-tune'],
  duration: '5412.8s',
  source: 'train_tts.py',
  parameters: [
    { name: 'learning_rate', value: 0.0001 },
    { name: 'batch_size', value: 32 },
  ],
  metrics: [
    { name: 'train/loss', value: 0.318 },
    { name: 'val/loss', value: 0.402 },
  ],
  models: [],
}

/** product:PROP-005 B-61: the re-run from the checkpoint of step 750 is an experiment of its own. */
const RERUN_NAME = 'tts-ft-v2-rerun-750'

export const ttsRerunExperiment: ExperimentDetails = {
  ...ttsExperiment,
  id: '5f02c7d19ab34e60',
  name: RERUN_NAME,
  status: 'failed',
  created_at: '2026/11/28 16:20:05',
  duration: '212.4s',
}

const RUN_A = ttsExperiment.id
const RUN_B = '8d14f2a6c05b93e7'

export const ttsModelsInfo: ModelsInfo = {
  [RUN_A]: { name: ttsExperiment.name, color: 'var(--p-primary-color)' },
}

export const ttsComparedInfo: ModelsInfo = {
  [RUN_A]: { name: 'tts-ft-v2', color: 'var(--p-charts-color-1)' },
  [RUN_B]: { name: 'tts-ft-v1', color: 'var(--p-charts-color-2)' },
}

export const ttsComparedParams: ModelStaticParams[] = [
  { modelId: RUN_A, learning_rate: 0.0001, batch_size: 32, warmup_steps: 200 },
  { modelId: RUN_B, learning_rate: 0.0003, batch_size: 16, warmup_steps: 0 },
]

// Deterministic wobble, so the values look logged.
function noise(index: number, amplitude: number): number {
  const random = Math.sin(index * 12.9898) * 43758.5453
  return (random - Math.floor(random) - 0.5) * 2 * amplitude
}

const DENSE = Array.from({ length: 41 }, (_, index) => index * 25)
export const MEDIA_STEPS = [0, 200, 400, 600, 800, 1000]
const DISTRIBUTION_STEPS = Array.from({ length: 21 }, (_, index) => index * 50)

function curve(start: number, end: number, rate: number, wobble: number, shift = 0): number[] {
  return DENSE.map((step, index) => +(end + (start - end) * Math.exp(-step / rate) + noise(index + shift, wobble)).toFixed(4))
}

function chart(
  name: string,
  start: number,
  end: number,
  rate: number,
  wobble: number,
  runs: string[],
  timeOnly = false,
): ChartPanel {
  return {
    kind: 'chart',
    name,
    timeOnly,
    series: runs.map((modelId, index) => ({
      modelId,
      x: DENSE,
      // The older run trained on a slower machine, so its line is longer on the time axis.
      seconds: DENSE.map((step) => step * (1.8 + index * 0.6)),
      y: curve(start, end * (1 + index * 0.18), rate * (1 + index * 0.4), wobble, index * 7),
    })),
  }
}

const SPECTROGRAM_COLORS = ['#0d0887', '#5c01a6', '#9c179e', '#cc4778', '#ed7953', '#fdb42f']
const COLUMNS = 32
const ROWS = 14

/** A mel spectrogram stand-in: noise at `progress` 0, clean harmonic bands at 1. */
export function spectrogram(seed: number, progress: number): string {
  let cells = ''
  for (let column = 0; column < COLUMNS; column++) {
    const syllable = Math.abs(Math.sin(column * 0.33 + seed * 1.7))
    for (let row = 0; row < ROWS; row++) {
      const band = 0.5 + 0.5 * Math.sin(row * 1.1 + Math.sin(column * 0.3 + seed) * 1.6)
      const target = band * syllable * (1 - row / (ROWS * 1.6))
      const random = 0.5 + noise(column * ROWS + row + seed * 97, 0.5)
      const value = Math.min(0.999, Math.max(0, progress * target + (1 - progress) * random * 0.8))
      const color = SPECTROGRAM_COLORS[Math.floor(value * SPECTROGRAM_COLORS.length)] ?? SPECTROGRAM_COLORS[0]
      cells += `<rect x="${column}" y="${ROWS - 1 - row}" width="1.02" height="1.02" fill="${color}"/>`
    }
  }
  const svg = `<svg xmlns="http://www.w3.org/2000/svg" width="${COLUMNS * 10}" height="${ROWS * 10}" viewBox="0 0 ${COLUMNS} ${ROWS}" preserveAspectRatio="none" shape-rendering="crispEdges">${cells}</svg>`
  return `data:image/svg+xml,${encodeURIComponent(svg)}`
}

const SENTENCES = ['sentence_01', 'sentence_02', 'sentence_03']

function mediaItems(runs: string[], withFrames: boolean): MediaItem[] {
  return runs.flatMap((modelId, runIndex) =>
    SENTENCES.slice(0, runs.length > 1 ? 2 : SENTENCES.length).map((label, index) => ({
      modelId,
      label,
      // The older run was stopped at step 800, so it has nothing at step 1000.
      lastStep: runIndex ? MEDIA_STEPS.length - 2 : undefined,
      frames: withFrames
        ? MEDIA_STEPS.map((_, step) =>
            spectrogram(index + 1, Math.min(1, (step / (MEDIA_STEPS.length - 1)) * (runIndex ? 0.75 : 1))),
          )
        : [],
    })),
  )
}

function media(name: string, kind: MediaPanel['kind'], runs: string[]): MediaPanel {
  return { kind, name, steps: MEDIA_STEPS, step: 5, view: 'step', items: mediaItems(runs, kind === 'image') }
}

const BINS = 28

function distribution(
  name: string,
  runs: string[],
  spread: (index: number, run: number) => number,
  range: [number, number] = [-0.3, 0.3],
): DistributionPanel {
  return {
    kind: 'distribution',
    name,
    steps: DISTRIBUTION_STEPS,
    range,
    runs: runs.map((modelId, run) => ({
      modelId,
      counts: DISTRIBUTION_STEPS.map((_, index) => {
        const sigma = spread(index, run)
        return Array.from({ length: BINS }, (_, bin) => {
          const value = -0.3 + ((bin + 0.5) / BINS) * 0.6
          return +Math.min(1, (0.03 / sigma) * Math.exp(-(value * value) / (2 * sigma * sigma))).toFixed(3)
        })
      }),
    })),
  }
}

const growing = (index: number, run: number) => 0.035 + index * (0.004 + run * 0.002)
const settling = (index: number, run: number) => 0.03 + (0.11 + run * 0.05) * Math.exp(-index / (5 + run * 4))

function build(runs: string[]): Panel[] {
  return [
    chart('train/loss', 2.1, 0.32, 180, 0.09, runs),
    chart('train/mel_loss', 1.6, 0.21, 220, 0.07, runs),
    chart('val/loss', 2.0, 0.4, 240, 0.006, runs),
    chart('val/mos_pred', 2.2, 4.2, 300, 0.03, runs),
    media('samples/audio', 'audio', runs),
    media('samples/mel_spectrogram', 'image', runs),
    distribution('weights/encoder.embed', runs, growing),
    distribution('weights/decoder.proj', runs, (index, run) => growing(index, run) * 1.4),
    // Gradients are tiny: the same shapes on an axis of ±3e-4.
    distribution('gradients/encoder.embed', runs, settling, [-3e-4, 3e-4]),
    distribution('gradients/decoder.proj', runs, (index, run) => settling(index, run) * 0.8, [-3e-4, 3e-4]),
    distribution('activations/encoder.out', runs, (index, run) => 0.09 - settling(index, run) * 0.3),
    chart('system/gpu_utilization', 35, 92, 40, 2.5, runs, true),
    chart('system/gpu_memory_gb', 6, 21.5, 30, 0.2, runs, true),
  ]
}

export type PanelOverrides = Record<string, Record<string, unknown>>

/** The sample panels, with per-panel changes by name (a story's state). */
function withOverrides(panels: Panel[], overrides: PanelOverrides): Panel[] {
  return panels.map((panel) => {
    const { add, noTime, ...rest } = overrides[panel.name] ?? {}
    let merged = { ...panel, ...rest } as Panel
    // `noTime: true`: the metric was logged without a time per value.
    if (merged.kind === 'chart' && noTime) {
      merged = { ...merged, series: merged.series.map(({ modelId, x, y }) => ({ modelId, x, y })) }
    }
    // `add: ['val/loss']` puts those metrics on this chart (product:PROP-005 B-35).
    if (merged.kind !== 'chart' || !Array.isArray(add)) return merged
    const added = (add as string[]).flatMap((name) => {
      const other = panels.find((item) => item.name === name)
      return other?.kind === 'chart' ? [{ name, series: other.series }] : []
    })
    return { ...merged, added }
  })
}

export function ttsPanels(overrides: PanelOverrides = {}): Panel[] {
  return withOverrides(build([RUN_A]), overrides)
}

export function ttsComparedPanels(overrides: PanelOverrides = {}): Panel[] {
  return withOverrides(build([RUN_A, RUN_B]), overrides)
}

/** A run that is still going: everything stops at step 400. */
export function ttsLivePanels(): Panel[] {
  return ttsPanels().map((panel): Panel => {
    if (panel.kind === 'chart') {
      return {
        ...panel,
        series: panel.series.map((series) => ({
          ...series,
          x: series.x.slice(0, 17),
          y: series.y.slice(0, 17),
          seconds: series.seconds?.slice(0, 17),
        })),
      }
    }
    if (panel.kind === 'distribution') {
      return {
        ...panel,
        steps: panel.steps.slice(0, 9),
        runs: panel.runs.map((run) => ({ ...run, counts: run.counts.slice(0, 9) })),
      }
    }
    return {
      ...panel,
      steps: panel.steps.slice(0, 3),
      step: 2,
      items: panel.items.map((item) => ({ ...item, frames: item.frames.slice(0, 3) })),
    }
  })
}

export function mediaPanel(name: string): MediaPanel {
  const panel = ttsPanels().find((item) => item.name === name)
  if (!panel || (panel.kind !== 'image' && panel.kind !== 'audio' && panel.kind !== 'video')) {
    throw new Error(`No sample media panel ${name}`)
  }
  return panel
}

/** A run of a million steps, logged every 1,000: of 1,000 logged steps every 20th is shown. */
export function longRunPanels(openStep?: number): Panel[] {
  const steps = Array.from({ length: 50 }, (_, index) => index * 20_000)
  return ttsPanels().map((panel): Panel => {
    if (panel.kind !== 'distribution') return panel
    const source = panel.runs[0]!.counts
    const counts = steps.map((_, index) => source[Math.min(source.length - 1, Math.floor((index * source.length) / steps.length))]!)
    return { ...panel, steps, shownEvery: 20, openStep, runs: [{ ...panel.runs[0]!, counts }] }
  })
}

/**
 * product:PROP-005 B-58, B-63: the checkpoints of the sample run. The training code keeps the
 * last two files, so the first is gone; one was re-run from.
 */
export const ttsCheckpoints: Checkpoint[] = [
  { step: 250, path: 'checkpoints/tts-ft-v2/step_250.pt', size: '412 MB', savedAt: '14:02', missing: true },
  { step: 500, path: 'checkpoints/tts-ft-v2/step_500.pt', size: '412 MB', savedAt: '14:31' },
  { step: 750, path: 'checkpoints/tts-ft-v2/step_750.pt', size: '412 MB', savedAt: '15:00', reruns: [RERUN_NAME] },
]

/**
 * product:PROP-005 B-58, B-59, B-61: a re-run from the checkpoint of step 750 with dense logging
 * (every step) up to the failure: the gradients widen, then turn into NaN.
 */
export function rerunPanels(): Panel[] {
  const steps = Array.from({ length: 50 }, (_, index) => 750 + index)
  const failed = [46, 47, 48, 49]
  return ttsPanels().map((panel): Panel => {
    if (panel.kind !== 'distribution') return panel
    const isGradient = panel.name.startsWith('gradients/')
    // The sample gradients narrow over the run; read backwards they widen, as before a failure.
    const source = isGradient ? [...panel.runs[0]!.counts].reverse() : panel.runs[0]!.counts
    const counts = steps.map((_, index) => source[Math.min(source.length - 1, Math.floor((index * source.length) / steps.length))]!)
    return { ...panel, steps, nanSteps: isGradient ? failed : undefined, runs: [{ ...panel.runs[0]!, counts }] }
  })
}

export function distributionPanel(name: string): DistributionPanel {
  const panel = ttsPanels().find((item) => item.name === name)
  if (!panel || panel.kind !== 'distribution') throw new Error(`No sample distribution panel ${name}`)
  return panel
}
