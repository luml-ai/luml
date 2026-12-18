import assert from 'node:assert/strict'
import { readFileSync } from 'node:fs'
import { fileURLToPath } from 'node:url'
import { runInNewContext } from 'node:vm'
import { loadPyodide } from 'pyodide'

process.chdir(fileURLToPath(new URL('../../frontend/public/', import.meta.url)))
const worker = { fetch }
runInNewContext(readFileSync('webworker.js', 'utf8'), {
  self: worker,
  importScripts(url) {
    assert.equal(url, 'https://cdn.jsdelivr.net/pyodide/v0.29.5/full/pyodide.js')
  },
  loadPyodide,
  AbortController,
  AbortSignal,
})
assert.equal(await worker.pyodideReadyPromise, true)
assert.equal(worker.pyodide.version, '0.29.5')

async function invoke(route, data) {
  let response
  worker.postMessage = (message) => {
    response = message
  }
  await worker.onmessage({ data: { message: 'invokeRoute', payload: { route, data } } })
  assert.ifError(response.error)
  const result = response.payload
  assert.equal(result.status, 'success', result.traceback)
  if (route.endsWith('/train')) {
    const artifact = Buffer.from(Object.values(result.model))
    assert.ok(artifact.includes('manifest.json'))
    assert.ok(!artifact.includes('pyfnx_utils') && !artifact.includes('pyfnx-utils'))
  }
  return result
}

const x = Array.from({ length: 60 }, (_, i) => i)
for (const task of ['tabular_classification', 'tabular_regression']) {
  const y = x.map((i) => (task === 'tabular_classification' ? Number(i >= 30) : i * 2))
  const trained = await invoke('/tabular/train', { task, data: { x, y }, target: 'y' })
  assert.ok(Number.isFinite(trained.test_metrics.SC_SCORE))
  const { predictions } = await invoke('/tabular/predict', {
    model_id: trained.model_id,
    data: { x: [1, 59] },
  })
  assert.equal(predictions.length, 2)
}

const date = x.slice(0, 24).map((i) => new Date(Date.UTC(2020, i, 1)).toISOString().slice(0, 10))
const y = date.map((_, i) => i + (i % 3))
const forecast = await invoke('/forecasting/train', {
  data: { date, y },
  date_col: 'date',
  target_col: 'y',
  frequency: 'month',
})
const predicted = await invoke('/forecasting/predict', {
  model_id: forecast.model_id,
  history: date.map((date, i) => ({ date, y: y[i] })),
  horizon: 2,
})
assert.equal(predicted.forecast.length, 2)
assert.ok(Number.isFinite(predicted.forecast[0].predicted_y))

globalThis.fetch = async (url) => {
  assert.equal(String(url), 'https://api.openai.com/v1/chat/completions')
  return Response.json({ choices: [{ message: { content: '{"result":"ok"}' } }] })
}
const provider = { providerId: 'openAi', modelId: 'test', providerSettings: { apiKey: 'test' } }
const input = { id: 'a', value: 'text', variant: 'input' }
const output = { id: 'b', value: 'result', variant: 'output' }
const prompt = await invoke('/prompt_optimization/train', {
  task_spec: {
    data: {
      nodes: [
        { id: 'in', data: { type: 'input', fields: [input] } },
        { id: 'process', data: { type: 'processor', fields: [input, output] } },
        { id: 'out', data: { type: 'output', fields: [output] } },
      ],
      edges: [
        { id: '1', sourceNode: 'in', sourceField: 'a', targetNode: 'process', targetField: 'a' },
        { id: '2', sourceNode: 'process', sourceField: 'b', targetNode: 'out', targetField: 'b' },
      ],
    },
    settings: {
      teacher: provider,
      student: provider,
      taskDescription: 'Reply ok',
      evaluationMode: 'Exact match',
      criteriaList: [],
      inputs: ['text'],
      outputs: ['result'],
    },
    trainingData: { text: ['train'], result: ['ok'] },
  },
})
const reply = await invoke('/prompt_optimization/predict', {
  model_id: prompt.model_id,
  data: { text: ['predict'] },
})
assert.equal(reply.predictions[0].result, 'ok')
