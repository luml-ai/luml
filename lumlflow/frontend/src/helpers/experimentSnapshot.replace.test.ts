import { readFileSync } from 'node:fs'
import { resolve } from 'node:path'
import { afterEach, beforeAll, describe, expect, it, vi } from 'vitest'
import sqlite3InitModule from '@sqlite.org/sqlite-wasm'
import {
  ExperimentSnapshotDatabaseProvider,
  type ExperimentSnapshotSource,
} from '@luml/experiments'
import { api } from '@/api/client'
import { ArchiveChangedError, workspaceApi } from '@/api/slices/workspace/workspace.api'
import { loadSnapshotSource } from './experimentSnapshot'

const PATH = '/work/run.luml'
const FIXTURE = resolve(
  __dirname,
  '../../../../sdk/python/sdk/tests/fixtures/experiment_snapshots/g_raw_sdk_0_5_0.tar',
)
const ROWS = 2000
const DATASET = 'replaced_set'
const CHUNK = 64 * 1024
const FIRST = 'row_00000'
const LAST = `row_${String(ROWS - 1).padStart(5, '0')}`

/** The raw `exp.db` of the SDK fixture: the first regular member named so in the tar. */
function fixtureDatabase(): Uint8Array {
  const tar = new Uint8Array(readFileSync(FIXTURE))
  for (let offset = 0; offset + 512 <= tar.length; ) {
    const header = tar.subarray(offset, offset + 512)
    const name = new TextDecoder().decode(header.subarray(0, 100)).replace(/\0.*$/s, '')
    const size = parseInt(new TextDecoder().decode(header.subarray(124, 136)).trim() || '0', 8)
    if (name === 'exp.db') return tar.slice(offset + 512, offset + 512 + size)
    offset += 512 + Math.ceil(size / 512) * 512
  }
  throw new Error('exp.db is missing from the fixture')
}

/** The same experiment with every eval scored `accuracy`: two runs of one producing cell. */
async function experimentDatabase(base: Uint8Array, accuracy: number): Promise<Uint8Array> {
  const sqlite3 = await sqlite3InitModule()
  const { capi, wasm } = sqlite3
  const db = new sqlite3.oo1.DB(':memory:')
  const pointer = wasm.allocFromTypedArray(base)
  const flags = capi.SQLITE_DESERIALIZE_FREEONCLOSE | capi.SQLITE_DESERIALIZE_RESIZEABLE
  capi.sqlite3_deserialize(db, 'main', pointer, base.length, base.length, flags)
  db.transaction(() => {
    const row = db.prepare(
      'INSERT INTO evals (id, dataset_id, inputs, outputs, scores) VALUES (?, ?, ?, ?, ?)',
    )
    for (let index = 0; index < ROWS; index++) {
      row
        .bind([
          `row_${String(index).padStart(5, '0')}`,
          DATASET,
          JSON.stringify({ question: `question ${index} `.repeat(8) }),
          JSON.stringify({ answer: `answer ${index}` }),
          JSON.stringify({ accuracy }),
        ])
        .stepReset()
    }
    row.finalize()
  })
  db.exec('VACUUM')
  const bytes = capi.sqlite3_js_db_export(db)
  db.close()
  return bytes
}

/**
 * The daemon's member endpoint over one path: it serves the archive at the path now, and
 * refuses a request bound to a version the path no longer holds (`?v=`), as `web.py` does.
 */
function daemon(initial: Uint8Array) {
  const state = { bytes: initial, version: 'v1' }
  const serve = (url: string, offset: number, length: number) => {
    const bound = new URL(url, 'http://daemon').searchParams.get('v')
    if (bound !== null && bound !== state.version) return { status: 409 as const }
    return { status: 206 as const, body: state.bytes.slice(offset, offset + length) }
  }
  const transport = {
    fetch: async (input: RequestInfo | URL, init?: RequestInit) => {
      const range = /bytes=(\d+)-(\d+)/.exec(new Headers(init?.headers).get('Range') ?? '')!
      const [start, end] = [Number(range[1]), Number(range[2])]
      const answer = serve(String(input), start, end - start + 1)
      if (answer.status === 409) return new Response(null, { status: 409 })
      return new Response(answer.body, {
        status: 206,
        headers: { 'Content-Range': `bytes ${start}-${end}/${state.bytes.length}` },
      })
    },
    readRangeSync: ({ url }: { url: string }, offset: number, length: number) => {
      const answer = serve(url, offset, length)
      if (answer.status === 409) throw new Error('Range request returned status 409')
      return answer.body
    },
  }
  return {
    transport,
    replace(bytes: Uint8Array) {
      state.bytes = bytes
      state.version = 'v2'
    },
  }
}

async function openSnapshot(transport: ReturnType<typeof daemon>['transport'], version?: string) {
  const source: ExperimentSnapshotSource = await loadSnapshotSource(
    PATH,
    { name: 'exp.db', size: older.length },
    version,
    new AbortController().signal,
  )
  // Read-ahead capped at one chunk: the database stands for one larger than the read-ahead
  // window, so a query caches only the pages it needs.
  const provider = new ExperimentSnapshotDatabaseProvider({
    transport,
    raw: { cache: { maxReadAheadBytes: CHUNK } },
  })
  await provider.init({ modelsInfo: [{ modelId: PATH, source }] })
  return provider
}

type SqlRows = { values: unknown[][] }[]

/** Runs `sql` on the snapshot's database as opened, to read only the pages it needs. */
function query(provider: ExperimentSnapshotDatabaseProvider, sql: string): unknown[][] {
  const [snapshot] = (
    provider as unknown as {
      _modelsSnapshots: { database: { exec(sql: string): SqlRows } }[]
    }
  )._modelsSnapshots
  return snapshot!.database.exec(sql)[0]?.values ?? []
}

const ACCURACY = "json_extract(scores, '$.accuracy')"

/** One eval's score, through its primary key: a few pages. */
function accuracyOf(provider: ExperimentSnapshotDatabaseProvider, id: string) {
  const sql = `SELECT ${ACCURACY} FROM evals WHERE dataset_id = '${DATASET}' AND id = '${id}'`
  return query(provider, sql)[0]?.[0]
}

/** Every score with its count: a scan of the whole table. */
function accuracies(provider: ExperimentSnapshotDatabaseProvider) {
  return query(
    provider,
    `SELECT ${ACCURACY} AS accuracy, count(*) FROM evals WHERE dataset_id = '${DATASET}'
     GROUP BY accuracy ORDER BY accuracy`,
  )
}

let older: Uint8Array
let newer: Uint8Array

beforeAll(async () => {
  const base = fixtureDatabase()
  older = await experimentDatabase(base, 0.1)
  newer = await experimentDatabase(base, 0.9)
  // Same layout, other values: only the bytes of the pages differ.
  expect(newer.length).toBe(older.length)
}, 60_000)

afterEach(() => vi.restoreAllMocks())

describe('an experiment archive replaced at the same path while it is open', () => {
  function issueTickets() {
    window.localStorage.setItem('lumlflow.flow.token', 'token')
    vi.spyOn(api, 'post').mockResolvedValue({ data: { expires: 1, signature: 'signed' } })
  }

  it('reproduces LM-1133: a reader without the version answers from both archives', async () => {
    issueTickets()
    const server = daemon(older)
    const provider = await openSnapshot(server.transport)
    expect(accuracyOf(provider, FIRST)).toBe(0.1)

    server.replace(newer)

    // Neither archive holds this: pages cached from the old one, the rest from the new one.
    expect(accuracyOf(provider, FIRST)).toBe(0.1)
    expect(accuracyOf(provider, LAST)).toBe(0.9)
    expect(accuracies(provider).map(([accuracy]) => accuracy)).toEqual([0.1, 0.9])
  })

  it('refuses every uncached read once the archive it was opened from is replaced', async () => {
    issueTickets()
    const server = daemon(older)
    const provider = await openSnapshot(server.transport, 'v1')
    expect(accuracyOf(provider, FIRST)).toBe(0.1)
    expect(vi.mocked(api.post).mock.calls[0]![2]!.params).toMatchObject({ v: 'v1' })

    server.replace(newer)

    // Cached pages still answer as the archive opened; any other read fails.
    expect(accuracyOf(provider, FIRST)).toBe(0.1)
    expect(() => accuracyOf(provider, LAST)).toThrow()
    expect(() => accuracies(provider)).toThrow()
    await expect(provider.getEvalById(PATH, LAST)).rejects.toMatchObject({
      modelId: PATH,
      code: 'snapshot-source-expired',
    })
    // A renewed URL is bound to the same version, and its ticket reports the change.
    vi.mocked(api.post).mockRejectedValueOnce(
      Object.assign(new Error('Request failed with status code 409'), {
        isAxiosError: true,
        response: { status: 409, data: { error: { kind: 'ArchiveChanged' } } },
      }),
    )
    await expect(workspaceApi.fileUrl(PATH, 'exp.db', 'v1')).rejects.toBeInstanceOf(
      ArchiveChangedError,
    )
  })

  it('reads an unchanged archive as before', async () => {
    issueTickets()
    const server = daemon(older)
    const provider = await openSnapshot(server.transport, 'v1')
    expect(accuracyOf(provider, FIRST)).toBe(0.1)
    expect(accuracyOf(provider, LAST)).toBe(0.1)
    expect(accuracies(provider)).toEqual([[0.1, ROWS]])
  })
})
