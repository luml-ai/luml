import type { TableProps } from '@/components/evals/evals.interface'
import type { EvalsInfo } from '@/interfaces/interfaces'

const datasetId = 'benchmark'
const inputs = Array.from({ length: 199 }, (_, i) => `feature_${i + 1}`)
const outputs = Array.from({ length: 50 }, (_, i) => `answer_${i + 1}`)
const scores = Array.from({ length: 50 }, (_, i) => `score_${i + 1}`)

const data = Array.from({ length: 10_000 }, (_, i): EvalsInfo => {
  const row: EvalsInfo = {
    id: `eval-${i + 1}`,
    dataset_id: datasetId,
    modelId: 'sample',
    inputs: {},
    outputs: {},
    scores: {},
    refs: {},
    metadata: {},
    annotations: null,
  }
  inputs.forEach((key, j) => (row.inputs[key] = (i + j) % 1000))
  outputs.forEach((key, j) => (row.outputs[key] = `Answer ${j + 1} for ${row.id}`))
  scores.forEach((key, j) => (row.scores[key] = ((i + j) % 101) / 100))
  return row
})

export const tableProps: TableProps = {
  datasetId,
  data,
  modelsInfo: { sample: { name: 'Sample', color: 'blue' } },
  columnsTree: [
    { title: 'id' },
    { title: 'inputs', children: inputs.map((key) => 'inputs.' + key) },
    { title: 'outputs', children: outputs.map((key) => 'outputs.' + key) },
    { title: 'scores', children: scores.map((key) => 'scores.' + key) },
  ],
  annotationsSummary: { feedback: [], expectations: [] },
  typedColumns: [],
  filters: [],
}
