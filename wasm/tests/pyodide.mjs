import assert from 'node:assert/strict'
import { readFileSync, writeFileSync } from 'node:fs'
import { join } from 'node:path'
import { fileURLToPath } from 'node:url'
import { runInNewContext } from 'node:vm'
import { loadPyodide } from 'pyodide'
import { parseCSV, tabularDateReplacer } from '../../frontend/src/lib/data-table/csv.ts'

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
worker.pyodide.runPython(`
from importlib.metadata import version

assert version("luml-express") == "0.1.0"
assert version("luml-sdk") == "0.7.0"
assert version("fnnx").startswith("0.2.")
`)

function readUpload(name, csv) {
  if (process.argv[2]) writeFileSync(join(process.argv[2], name + '.csv'), csv)
  const table = parseCSV(csv)
  return Object.fromEntries(table.columnNames().map((column) => [column, table.array(column)]))
}

async function workerRequest(route, data) {
  let response
  worker.postMessage = (message, transfer) => {
    response = structuredClone(message, { transfer })
  }
  const replacer = route.startsWith('/tabular/') ? tabularDateReplacer : undefined
  const payload = JSON.parse(JSON.stringify(data, replacer))
  await worker.onmessage({ data: { message: 'invokeRoute', payload: { route, data: payload } } })
  assert.ifError(response.error)
  return response.payload
}

async function invoke(route, data, name = data.task ?? 'forecasting') {
  const result = await workerRequest(route, data)
  assert.equal(result.status, 'success', result.traceback)
  if (route.endsWith('/train')) {
    assert.ok(result.model instanceof Uint8Array)
    const artifact = Buffer.from(result.model)
    assert.ok(artifact.includes('manifest.json'))
    assert.ok(!artifact.includes('pyfnx_utils') && !artifact.includes('pyfnx-utils'))
    assert.ok(artifact.includes('model_card.zip'))
    if (route === '/tabular/train') {
      assert.ok(artifact.includes('luml.ai::reference_profile:v1'))
      assert.ok(artifact.includes('/reference_profile.json'))
    } else if (route === '/prompt_optimization/train') {
      assert.ok(artifact.includes('luml-express[prompt-opt]=='))
      assert.ok(!artifact.includes('training-api-key'))
      assert.ok(!artifact.includes('class Graph:'))
    }
    if (process.argv[2]) {
      writeFileSync(join(process.argv[2], name + '.luml'), artifact)
    }
  }
  return result
}

const classification = ['x,z,day,code,y']
for (let i = 1; i <= 30; i++) {
  // The two numerical features have correlation 0.8 on complete rows.
  for (const [x, z] of [
    [i, 4 * i],
    [-i, -4 * i],
    [0, 3 * i],
    [0, -3 * i],
  ]) {
    const code = i % 2
    const day = i % 3
    classification.push(`${x},${z},2020-01-0${day + 1},${code}.0,${Number(day === code)}.0`)
  }
}
classification.push(',0,2020-01-01,0.0,1.0', '1,2,2020-01-02,1.0,')
for (const [task, target, csv] of [
  ['tabular_classification', 'y', classification.join('\n')],
  ['tabular_regression', 'charges', readFileSync('data/insurance.csv', 'utf8')],
]) {
  const data = readUpload(task, csv)
  const trained = await invoke('/tabular/train', { task, data, target })
  assert.ok(Number.isFinite(trained.test_metrics.SC_SCORE))
  delete data[target]
  const { predictions } = await invoke('/tabular/predict', {
    model_id: trained.model_id,
    data,
  })
  assert.equal(predictions.length, Object.values(data)[0].length)
  if (process.argv[2]) {
    writeFileSync(join(process.argv[2], task + '.json'), JSON.stringify(predictions))
  }
}

const grouped = await invoke(
  '/tabular/train',
  {
    task: 'tabular_classification',
    data: readUpload('grouped', classification.join('\n')),
    target: 'y',
    preset: 'fast',
    groups: ['day', 'code'],
  },
  'grouped',
)
assert.deepEqual(Object.keys(grouped.predicted_data).sort(), ['<=PREDICTED=>', 'x', 'y', 'z'])

const regression = { task: 'tabular_regression', target: 'y', groups: ['site'] }
const holdout = Array.from({ length: 2500 }, (_, i) => {
  const x = i % 50
  return `${x},${x},${2 * x}`
})
const balanced = await invoke(
  '/tabular/train',
  { ...regression, data: readUpload('holdout', ['site,x,y', ...holdout].join('\n')) },
  'holdout',
)
assert.equal(balanced.predicted_data_type, 'test')

const identifiers = Array.from({ length: 80 }, (_, i) => {
  const site = 9007199254740992n + BigInt(i % 4)
  return `${site},${i},${2 * i}`
})
const idData = readUpload('identifiers', ['site,x,y', ...identifiers].join('\n'))
await invoke(
  '/tabular/train',
  { ...regression, data: idData },
  'identifiers',
)

const columns = ['amount', '2024', '2023', 'stamp', 'code', 'y']
const typedRows = Array.from({ length: 160 }, (_, i) => {
  const stamp = new Date(Date.UTC(2023, 0, i + 1, 3, 4)).toISOString().replace('.000Z', 'Z')
  const id = 9007199254740992n + BigInt(i % 4)
  const code = i < 100 ? i % 2 : id
  return [i % 7 ? i : 'NA', id, i % 3, stamp, code, code].join(',')
})
const typed = readUpload('typed', [columns.join(','), ...typedRows].join('\n'))
const exact = await invoke(
  '/tabular/train',
  { task: 'tabular_classification', data: typed, columns, target: 'y', preset: 'fast' },
  'typed',
)
assert.deepEqual(exact.predicted_data['2024'], typed['2024'].slice(0, 100))
assert.equal(exact.predicted_data.stamp[1], '2023-01-02T03:04:00Z')

const rows = Array.from({ length: 100 }, (_, i) => `${i % 5},${i},${2 * i}`)
const bestData = readUpload('best', ['site,x,y', ...rows].join('\n'))
for (const [limit, candidates] of [[5, 1], [50, 4]]) {
  worker.pyodide.runPython(`
from dataclasses import replace
from itertools import count
from unittest.mock import patch
from luml_express.tabular import _BEST_SEARCH
from luml_express.worker import Store

# Compare the same trial on both platforms independently of wall-clock speed.
patch("luml_express.tabular._BEST_SEARCH", replace(_BEST_SEARCH, n_trials=1)).start()

patch("falcon.tabular.training.monotonic", return_value=0).start()
patch("falcon.tabular.candidates.monotonic", side_effect=count()).start()
`)
  try {
    const best = await invoke(
      '/tabular/train',
      { ...regression, data: bestData, preset: 'best', time_limit: limit },
      `best-${limit}`,
    )
    worker.pyodide.runPython(`
board = Store.get("${best.model_id}").predictor.leaderboard()
assert len(board) == ${candidates}
assert board.iloc[0]["candidate"] == "hpo_hist_gradient_boosting_trial_0"
`)
  } finally {
    worker.pyodide.runPython('patch.stopall()')
  }
}

const monthly = Array.from({ length: 48 }, (_, i) => {
  const date = new Date(Date.UTC(2020, i, 1)).toISOString().slice(0, 10)
  return `${date},${i + (i % 3)}`
})
const data = readUpload('forecasting', ['date,y', ...monthly].join('\n'))
const forecast = await invoke('/forecasting/train', {
  data,
  date_col: 'date',
  target_col: 'y',
  frequency: 'month',
})
const predicted = await invoke('/forecasting/predict', {
  model_id: forecast.model_id,
  history: data.date.map((date, i) => ({ date, y: data.y[i] })).slice(-20),
  horizon: 2,
})
assert.equal(predicted.forecast.length, 2)
assert.ok(Math.abs(predicted.forecast[0].predicted_y - 48) < 1e-6)

const retail = readUpload('retail', readFileSync('data/retail_sales.csv', 'utf8'))
const known = await invoke(
  '/forecasting/train',
  {
    data: retail,
    date_col: 'date',
    target_col: 'sales',
    frequency: 'month',
    aux_cols: ['marketing_spend'],
    known_future_cols: ['marketing_spend'],
    preview_horizon: null,
  },
  'retail',
)
const nextMonth = await invoke('/forecasting/predict', {
  model_id: known.model_id,
  history: retail,
  horizon: 1,
  future: [{ date: '2024-01-01', marketing_spend: 329 }],
})
assert.ok(Number.isFinite(nextMonth.forecast[0].predicted_sales))

globalThis.fetch = async (url, { body }) => {
  assert.equal(String(url), 'https://api.openai.com/v1/chat/completions')
  const payload = JSON.parse(new TextDecoder().decode(body))
  assert.equal(payload.model, 'gpt-6-luna')
  assert.ok(!('temperature' in payload) && !('n' in payload))
  if (payload.response_format) assert.equal(payload.messages[0].role, 'developer')
  return Response.json({ choices: [{ message: { content: '{"result":"ok"}' } }] })
}
const provider = {
  providerId: 'openAi',
  modelId: 'gpt-6-luna',
  providerSettings: { apiKey: 'training-api-key' },
}
const input = { id: 'a', value: 'text', variant: 'input' }
const output = { id: 'b', value: 'result', variant: 'output' }
const promptData = {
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
}
const prompt = await invoke('/prompt_optimization/train', promptData, 'prompt_optimization')
const reply = await invoke('/prompt_optimization/predict', {
  model_id: prompt.model_id,
  data: { text: ['predict'] },
})
assert.equal(reply.predictions[0].result, 'ok')

let searchCalls = 0
globalThis.fetch = async (url, { body }) => {
  const { messages, response_format } = JSON.parse(new TextDecoder().decode(body))
  searchCalls++
  const answers = response_format
    ? [messages[0].content.includes('Say ok') ? '{"result":"ok"}' : '{"result":"wrong"}']
    : ['Say ok', 'Say something else']
  return Response.json({ choices: answers.map((content) => ({ message: { content } })) })
}
const searchData = structuredClone(promptData)
searchData.task_spec.trainingData = {
  text: Array.from({ length: 64 }, (_, i) => String(i)),
  result: Array(64).fill('ok'),
}
const optimized = await invoke('/prompt_optimization/train', searchData, 'search')
assert.ok(searchCalls <= 512)
const optimizedReply = await invoke('/prompt_optimization/predict', {
  model_id: optimized.model_id,
  data: { text: ['test'] },
})
assert.equal(optimizedReply.predictions[0].result, 'ok')

const custom = {
  providerId: 'custom',
  modelId: 'student',
  providerSettings: { apiFormat: 'anthropic', apiBase: 'https://gateway.test/v1' },
}
promptData.task_spec.settings.teacher = { ...provider, providerId: 'anthropic', modelId: 'claude-sonnet-5-5' }
promptData.task_spec.settings.student = custom
globalThis.fetch = async (url, { headers, body }) => {
  const payload = JSON.parse(new TextDecoder().decode(body))
  assert.equal(headers['anthropic-dangerous-direct-browser-access'], 'true')
  if (payload.model === 'student') {
    assert.equal(String(url), 'https://gateway.test/v1/messages')
    assert.equal(headers['x-api-key'], undefined)
    assert.equal(payload.output_config.format.type, 'json_schema')
  } else {
    assert.equal(String(url), 'https://api.anthropic.com/v1/messages')
    assert.equal(headers['x-api-key'], 'training-api-key')
    assert.ok(!('temperature' in payload))
  }
  return Response.json({ content: [{ type: 'text', text: '{"result":"ok"}' }] })
}
const trainedCustom = await invoke('/prompt_optimization/train', promptData, 'custom')
const prediction = { model_id: trainedCustom.model_id, data: { text: ['test'] } }
assert.equal((await invoke('/prompt_optimization/predict', prediction)).predictions[0].result, 'ok')

globalThis.origin = 'https://app.test'
globalThis.fetch = async () => {
  throw new TypeError('Failed to fetch')
}
const failure = await workerRequest('/prompt_optimization/predict', prediction)
assert.equal(failure.status, 'error')
assert.match(failure.error_message, /allow the app origin https:\/\/app\.test.*CORS/)
