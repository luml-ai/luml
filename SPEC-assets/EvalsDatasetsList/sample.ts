// Sample for the stories: evals of the text-to-speech fine-tune from ../ExperimentPanels/sample.
import type { EvalsColumnGroup, EvalsDatasetData, EvalsRow } from '@/blocks/EvalsDatasetsList/evals'
import { spectrogram, ttsComparedInfo, ttsModelsInfo } from '../ExperimentPanels/sample'

const groups: EvalsColumnGroup[] = [
  { kind: 'id', title: 'ID', children: [] },
  { kind: 'inputs', title: 'inputs', children: [{ key: 'inputs.text', label: 'text' }] },
  {
    kind: 'outputs',
    title: 'outputs',
    children: [
      { key: 'outputs.audio', label: 'audio' },
      { key: 'outputs.mel_spectrogram', label: 'mel_spectrogram' },
    ],
  },
  { kind: 'refs', title: 'references', children: [{ key: 'refs.audio', label: 'audio' }] },
  {
    kind: 'scores',
    title: 'scores',
    children: [
      { key: 'scores.mos_pred', label: 'mos_pred' },
      { key: 'scores.wer', label: 'wer' },
    ],
  },
]

const TEXTS = [
  'The invoice was sent on Monday.',
  'Please restart the router and wait two minutes.',
  'Your order number is 4 4 7 1 9.',
  'The meeting moved to half past three.',
]
const MOS = [4.31, 4.12, 3.07, 4.24]
const WER = [0.02, 0.04, 0.21, 0.03]

function row(index: number, quality: number): EvalsRow {
  return {
    id: `eval-000${index + 1}`,
    'inputs.text': TEXTS[index],
    'outputs.audio': { audio: true },
    'outputs.mel_spectrogram': { image: spectrogram(index + 1, quality) },
    'refs.audio': { audio: true },
    'scores.mos_pred': Number((MOS[index]! * quality).toFixed(2)),
    'scores.wer': Number((WER[index]! / quality).toFixed(2)),
  }
}

export const ttsEvalsDataset: EvalsDatasetData = {
  datasetId: 'tts-golden-sentences',
  scores: [
    { name: 'mos_pred', value: 3.935 },
    { name: 'wer', value: 0.075 },
  ],
  groups,
  rows: TEXTS.map((_, index) => row(index, 1)),
}

/** A second dataset whose outputs are videos (a talking-head model driven by the same audio). */
export const lipSyncEvalsDataset: EvalsDatasetData = {
  datasetId: 'lip-sync-golden',
  scores: [{ name: 'sync_score', value: 0.812 }],
  groups: [
    { kind: 'id', title: 'ID', children: [] },
    { kind: 'inputs', title: 'inputs', children: [{ key: 'inputs.audio', label: 'audio' }] },
    { kind: 'outputs', title: 'outputs', children: [{ key: 'outputs.video', label: 'video' }] },
    { kind: 'refs', title: 'references', children: [{ key: 'refs.video', label: 'video' }] },
    { kind: 'scores', title: 'scores', children: [{ key: 'scores.sync_score', label: 'sync_score' }] },
  ],
  rows: [0.88, 0.84, 0.71].map((score, index) => ({
    id: `eval-000${index + 1}`,
    'inputs.audio': { audio: true },
    'outputs.video': { video: true },
    'refs.video': { video: true },
    'scores.sync_score': score,
  })),
}

export const imagePreview = {
  title: 'eval-0003 · outputs.mel_spectrogram',
  fileName: 'eval-0003_mel_spectrogram.png',
  image: spectrogram(3, 1),
}

export const videoPreview = { title: 'eval-0002 · outputs.video', fileName: 'eval-0002_video.mp4', video: true as const }

const [RUN_A, RUN_B] = Object.keys(ttsComparedInfo) as [string, string]

function bars(values: [number, number]) {
  return [RUN_A, RUN_B].map((modelId, index) => ({
    modelId,
    modelName: ttsComparedInfo[modelId]!.name,
    color: ttsComparedInfo[modelId]!.color,
    value: values[index]!,
  }))
}

export const ttsComparedEvalsDataset: EvalsDatasetData = {
  datasetId: 'tts-golden-sentences',
  scores: [],
  charts: [
    { scoreName: 'mos_pred', data: bars([3.935, 3.148]) },
    { scoreName: 'wer', data: bars([0.075, 0.094]) },
  ],
  groups: [groups[0]!, { kind: 'modelId', title: 'Artifact name', children: [] }, ...groups.slice(1)],
  rows: TEXTS.slice(0, 2).flatMap((_, index) => [
    { ...row(index, 1), modelId: RUN_A, __isFirstInGroup: true, __hasNextInGroup: true },
    { ...row(index, 0.8), modelId: RUN_B },
  ]),
}

export { ttsComparedInfo, ttsModelsInfo }
