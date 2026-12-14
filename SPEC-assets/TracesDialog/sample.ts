// Sample for the stories: one eval of the text-to-speech fine-tune.
import { spectrogram } from '../ExperimentPanels/sample'
import type { SampleItem } from './TracesItem.vue'
import type { MediaEvalModel } from './TracesModel.vue'

export function model(name: string, quality: number, mos: number, wer: number): MediaEvalModel {
  return {
    id: name,
    name,
    outputs: [
      { title: 'audio', media: { audio: true } },
      { title: 'mel_spectrogram', media: { image: spectrogram(3, quality) } },
    ],
    refs: [{ title: 'audio', media: { audio: true } }],
    scores: [
      { name: 'mos_pred', value: mos },
      { name: 'wer', value: wer },
    ],
    annotations: [],
    traceExists: false,
  }
}

export const textInput: SampleItem[] = [{ title: 'text', text: 'Your order number is 4 4 7 1 9.' }]
export const audioInput: SampleItem[] = [{ title: 'audio', media: { audio: true } }]

export const lipSyncModel: MediaEvalModel = {
  ...model('lip-sync-v1', 1, 0, 0),
  outputs: [{ title: 'video', media: { video: true } }],
  refs: [{ title: 'video', media: { video: true } }],
  scores: [{ name: 'sync_score', value: 0.84 }],
}
