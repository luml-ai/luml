import { beforeAll, describe, expect, it } from 'vitest'
import { ExperimentSnapshotDatabaseProvider } from '../ExperimentSnapshotDatabaseProvider'
import { readSnapshotTraits } from '../ExperimentSnapshotTraits'
import { readMetricBuckets, readMetricCatalog } from '../snapshotMetricQueries'
import { memoryDatabase } from './helpers/memoryDatabase'
import {
  INVALID_LEVEL,
  NEEDS_NEWER_READER,
  READ_FAILED,
  TOO_MANY_BUCKETS,
} from '@/metric-buckets/types'
import type {
  ExperimentMetricCatalog,
  ExperimentResult,
  MetricBucket,
  MetricBucketsRequest,
  MetricBucketsResponse,
  MetricCatalogsRequest,
} from '@/metric-buckets/types'
import { MetricBucketStore, type ChartState } from '@/metric-buckets/MetricBucketStore'
import {
  legacyCatalog,
  oracleBuckets,
  oracleCatalog,
  rawBuffer,
  revision2Database,
  revision3Database,
  zipped,
  type MetricPoint,
  type OracleBucket,
} from './helpers/metricDatabases'
import { GENERATED_KEYS, generatedMetrics, SUB_RANGES } from './helpers/generatedMetrics'
import { indexTar, readFixtureTar } from './helpers/snapshotSources'

const LEVELS = Array.from({ length: 15 }, (_, level) => level)

function valueOf<T>(result: ExperimentResult<T> | undefined): T {
  if (!result?.ok) throw new Error(`expected a value, got ${JSON.stringify(result)}`)
  return result.value
}

/** Exact on every field except `sum`, which the contract compares within 1e-9 of sum(|v|). */
function expectSameBuckets(actual: MetricBucket[], expected: OracleBucket[], label: string) {
  const exact = (bucket: MetricBucket) => ({ ...bucket, sum: bucket.sum === null })
  expect(actual.map(exact), label).toEqual(
    expected.map(({ sumAbs: _sumAbs, ...bucket }) => exact(bucket)),
  )
  actual.forEach((bucket, index) => {
    const reference = expected[index]
    if (bucket.sum === null || !reference || reference.sum === null) return
    expect(Math.abs(bucket.sum - reference.sum), label).toBeLessThanOrEqual(1e-9 * reference.sumAbs)
  })
}

async function providerFor(
  sources: { modelId: string; db: Uint8Array; zip?: boolean }[],
): Promise<ExperimentSnapshotDatabaseProvider> {
  const provider = new ExperimentSnapshotDatabaseProvider()
  const modelsInfo = await Promise.all(
    sources.map(async ({ modelId, db, zip }) =>
      zip
        ? { modelId, buffer: await zipped(db) }
        : { modelId, source: { kind: 'raw' as const, buffer: rawBuffer(db) } },
    ),
  )
  await provider.init({ modelsInfo })
  return provider
}

function seriesOf(response: MetricBucketsResponse, key: string) {
  const series = response.series.find((item) => item.key === key)
  if (!series) throw new Error(`no series ${key}`)
  return series
}

describe('metric bucket times', () => {
  it('returns unknown times on a legacy table without a timestamp column', async () => {
    const db = await revision2Database(
      [{ key: 'loss', step: 0, value: 3 }],
      'ALTER TABLE dynamic_metrics DROP COLUMN logged_at',
    )
    const provider = await providerFor([{ modelId: 'legacy', db }])
    const [result] = await provider.getMetricBuckets({
      keys: ['loss'],
      level: 0,
      include_time: true,
    })
    expect(seriesOf(valueOf(result), 'loss').buckets).toMatchObject([
      { first_logged_ms: null, last_logged_ms: null, start_ms: null },
    ])
  })

  it('uses the earliest log across keys in old raw and zipped exports, even for a subrange', async () => {
    const start = 1_700_000_000_000
    const provider = await providerFor([
      {
        modelId: 'legacy',
        zip: true,
        db: await revision2Database(
          [],
          `
          INSERT INTO dynamic_metrics VALUES
            ('first', 1, 0, '2023-11-14 22:13:20'),
            ('loss', 2, 5, '2023-11-14T23:13:20.005999+01:00'),
            ('loss', 3, 6, '2023-11-14 22:13:20.006'),
            ('untimed', 4, 6, NULL);
        `,
        ),
      },
      {
        modelId: 'raw',
        db: await revision3Database([
          { key: 'first', step: 0, value: 1 },
          { key: 'loss', step: 5, value: 2 },
          { key: 'loss', step: 6, value: 3 },
        ]),
      },
    ])
    for (const level of [1, 3, 13]) {
      const results = await provider.getMetricBuckets({
        keys: ['loss', 'untimed'],
        start_step: 6,
        level,
        include_time: true,
      })
      for (const result of results) {
        expect(seriesOf(valueOf(result), 'loss').buckets).toMatchObject([
          { first_logged_ms: start + 5, last_logged_ms: start + 6, start_ms: start },
        ])
      }
      expect(seriesOf(valueOf(results[0]), 'untimed').buckets).toMatchObject([
        { first_logged_ms: null, last_logged_ms: null, start_ms: start },
      ])
    }
  })

  it('combines stored and migrated bucket times before aggregating and uses the exported start', async () => {
    const db = await memoryDatabase()
    db.run(`
      PRAGMA user_version = 5;
      CREATE TABLE experiment_info (key TEXT, value TEXT);
      INSERT INTO experiment_info VALUES ('start_ms', '1000');
      CREATE TABLE exp_schema_info (key TEXT, value TEXT);
      INSERT INTO exp_schema_info VALUES ('bucket_min_level', '1'), ('bucket_max_level', '1');
      CREATE TABLE metric_keys (id INTEGER PRIMARY KEY, key TEXT);
      INSERT INTO metric_keys VALUES (1, 'loss');
      CREATE TABLE metric_points (metric_id INTEGER, step INTEGER, value REAL, logged_ms INTEGER);
      INSERT INTO metric_points VALUES (1, 0, 1, 1080), (1, 1, 2, 1030), (1, 4, 3, 1100);
      CREATE TABLE metric_buckets (level, metric_id, bucket, count, finite_count, min, max, sum,
                                   first_step, last_step, first_logged_ms, last_logged_ms);
      INSERT INTO metric_buckets VALUES (1, 1, 0, 2, 2, 1, 2, 3, 0, 1, NULL, NULL),
                                        (1, 1, 1, 1, 1, 3, 3, 3, 4, 4, 1100, 1100);
    `)
    const traits = readSnapshotTraits(db)
    const catalog = readMetricCatalog(db, traits)
    const buckets = (level: number, include_time = true) =>
      readMetricBuckets(db, traits, 'run', catalog, { keys: ['loss'], level, include_time })
        .series[0]!.buckets
    expect(buckets(1, false)[0]).not.toHaveProperty('first_logged_ms')
    expect(buckets(0)[0]).toMatchObject({
      first_logged_ms: 1080,
      last_logged_ms: 1080,
      start_ms: 1000,
    })
    expect(buckets(1)).toMatchObject([
      { first_logged_ms: 1030, last_logged_ms: 1080, start_ms: 1000 },
      { first_logged_ms: 1100, last_logged_ms: 1100, start_ms: 1000 },
    ])
    expect(buckets(2)).toMatchObject([
      { first_logged_ms: 1030, last_logged_ms: 1100, start_ms: 1000 },
    ])
    db.close()
  })
})

describe('metric catalog and buckets on revision 2 and revision 3 databases', () => {
  const points = generatedMetrics()
  let provider: ExperimentSnapshotDatabaseProvider

  beforeAll(async () => {
    provider = await providerFor([
      { modelId: 'rev2', db: await revision2Database(points), zip: true },
      { modelId: 'rev3', db: await revision3Database(points) },
    ])
  })

  it('returns identical catalogs equal to the brute-force summary', async () => {
    const [rev2, rev3] = (await provider.getMetricCatalogs()).map(valueOf)
    const metrics = oracleCatalog(points)

    expect(metrics.map((entry) => entry.key)).toEqual(GENERATED_KEYS)
    expect(rev2).toEqual({
      revision: 2,
      bucket_min_level: null,
      bucket_max_level: null,
      skipped_rows: 0,
      metrics: legacyCatalog(metrics),
      panelOrder: [...new Set(points.map((point) => point.key))],
    } satisfies ExperimentMetricCatalog)
    expect(rev3).toEqual({
      revision: 3,
      bucket_min_level: 3,
      bucket_max_level: 12,
      skipped_rows: 0,
      metrics,
    })
  })

  it('returns the same buckets at every level 0-14 and sub-range from every source', async () => {
    for (const level of LEVELS) {
      for (const [start, end] of SUB_RANGES) {
        const results = await provider.getMetricBuckets({
          keys: [...GENERATED_KEYS, 'missing'],
          start_step: start,
          end_step: end,
          level,
        })
        const [rev2, rev3] = results.map(valueOf)
        for (const key of GENERATED_KEYS) {
          const expected = oracleBuckets(points, key, level, start, end)
          const label = `${key} level ${level} [${start}, ${end}]`
          expectSameBuckets(seriesOf(rev2!, key).buckets, expected, `rev2 ${label}`)
          expectSameBuckets(seriesOf(rev3!, key).buckets, expected, `rev3 ${label}`)
          expect(seriesOf(rev3!, key).first_step).toBe(seriesOf(rev2!, key).first_step)
        }
        for (const response of [rev2!, rev3!]) {
          expect(seriesOf(response, 'missing')).toEqual({
            key: 'missing',
            first_step: null,
            last_step: null,
            buckets: [],
            skipped_rows: 0,
          })
          expect(response.level).toBe(level)
        }
      }
    }
  }, 60_000)

  it('reports the metric range, not the requested one, and orders series as requested', async () => {
    const [rev3] = (
      await provider.getMetricBuckets({
        modelIds: ['rev3'],
        keys: ['warmup', 'loss'],
        start_step: 10,
        end_step: 20,
        level: 1,
      })
    ).map(valueOf)

    expect(rev3!.series.map((series) => series.key)).toEqual(['warmup', 'loss'])
    expect(seriesOf(rev3!, 'loss')).toMatchObject({ first_step: 0, last_step: 2999 })
    expect(seriesOf(rev3!, 'loss').buckets.map((bucket) => bucket.bucket)).toEqual([2, 3, 4, 5])
    expect(seriesOf(rev3!, 'warmup').buckets).toEqual([])
  })

  it('rejects a series of more than 20,000 buckets with a typed per-experiment error', async () => {
    const many: MetricPoint[] = Array.from({ length: 20_001 }, (_, step) => ({
      key: 'dense',
      step,
      value: step,
    }))
    const capped = await providerFor([
      { modelId: 'dense', db: await revision3Database(many) },
      { modelId: 'other', db: await revision3Database(points) },
    ])

    const [dense, other] = await capped.getMetricBuckets({ keys: ['dense', 'loss'], level: 0 })
    expect(dense).toMatchObject({ modelId: 'dense', ok: false, error: { code: TOO_MANY_BUCKETS } })
    expect(other).toMatchObject({ modelId: 'other', ok: true })
    const [fits] = await capped.getMetricBuckets({ modelIds: ['dense'], keys: ['dense'], level: 1 })
    expect(valueOf(fits).series[0]!.buckets).toHaveLength(5001)
  })
})

describe('a bucket request for more keys than one compound SELECT holds', () => {
  const keys = Array.from({ length: 1001 }, (_, index) => `k${String(index).padStart(4, '0')}`)
  const points: MetricPoint[] = keys.flatMap((key, index) =>
    Array.from({ length: 3 }, (_, step) => ({ key, step: step * 7, value: index + step })),
  )
  let provider: ExperimentSnapshotDatabaseProvider

  beforeAll(async () => {
    provider = await providerFor([
      { modelId: 'rev2', db: await revision2Database(points), zip: true },
      { modelId: 'rev3', db: await revision3Database(points) },
    ])
  })

  it.each([
    [501, 0],
    [1001, 0],
    [501, 3],
    [1001, 14],
  ])(
    'answers %i keys at level %i as per-key reads do, in request order',
    async (count, level) => {
      const requested = keys.slice(0, count).reverse()
      const together = (await provider.getMetricBuckets({ keys: requested, level })).map(valueOf)
      const oneByOne = await Promise.all(
        ['rev2', 'rev3'].map(async (modelId) =>
          Promise.all(
            requested.map(async (key) => {
              const [result] = await provider.getMetricBuckets({
                modelIds: [modelId],
                keys: [key],
                level,
              })
              return valueOf(result).series[0]
            }),
          ),
        ),
      )

      expect(together.map((response) => response.series)).toEqual(oneByOne)
      expect(together[0]!.series[0]!.buckets.length).toBeGreaterThan(0)
    },
    60_000,
  )
})

describe('a database that stores levels 2 to 4 only, with text and BLOB values', () => {
  const points: MetricPoint[] = [
    ...generatedMetrics(5),
    ...Array.from({ length: 300 }, (_, index) => ({
      key: 'mixed',
      step: index * 7 - 900,
      value: index % 5 === 0 ? 'text' : index % 7 === 0 ? new Uint8Array([0, 255]) : index - 150,
    })),
  ]
  const keys = [...GENERATED_KEYS, 'mixed']
  let provider: ExperimentSnapshotDatabaseProvider

  beforeAll(async () => {
    provider = await providerFor([
      { modelId: 'rev2', db: await revision2Database(points), zip: true },
      {
        modelId: 'narrow',
        db: await revision3Database(points, { bucketLevels: { min: 2, max: 4 } }),
      },
    ])
  })

  it('reads the level range from exp_schema_info and counts non-numeric values only', async () => {
    const [rev2Result, narrowResult] = await provider.getMetricCatalogs()
    const narrow = valueOf(narrowResult)
    expect(narrow).toMatchObject({ bucket_min_level: 2, bucket_max_level: 4 })
    expect(narrow.metrics).toEqual(oracleCatalog(points))
    expect(valueOf(rev2Result).metrics).toEqual(legacyCatalog(narrow.metrics))
    const mixed = narrow.metrics.find((entry) => entry.key === 'mixed')
    expect(mixed).toMatchObject({ count: 300, min: -149, max: 149 })
  })

  // Above level 4 every metric has many stored top-level buckets, so each coarse bucket is
  // aggregated from several children.
  it('matches the oracle from raw points, stored levels and coarse aggregates', async () => {
    for (let level = 0; level <= 9; level++) {
      for (const [start, end] of SUB_RANGES) {
        const results = await provider.getMetricBuckets({
          keys,
          start_step: start,
          end_step: end,
          level,
        })
        for (const response of results.map(valueOf)) {
          for (const key of keys) {
            expectSameBuckets(
              seriesOf(response, key).buckets,
              oracleBuckets(points, key, level, start, end),
              `${key} level ${level} [${start}, ${end}]`,
            )
          }
        }
      }
    }
  }, 60_000)
})

describe('a chart through the store and the database provider', () => {
  it('reads five keys of five lengths with one query per experiment', async () => {
    const lengths = [10, 300, 1000, 2500, 4000]
    const points: MetricPoint[] = lengths.flatMap((length, index) =>
      Array.from({ length }, (_, step) => ({ key: `k${index}`, step: step - 7, value: step })),
    )
    const provider = await providerFor([
      { modelId: 'rev2', db: await revision2Database(points), zip: true },
      { modelId: 'rev3', db: await revision3Database(points) },
    ])
    const calls: MetricBucketsRequest[] = []
    const source = {
      getExperimentStatuses: () => provider.getExperimentStatuses(),
      getMetricCatalogs: (request?: MetricCatalogsRequest) => provider.getMetricCatalogs(request),
      getMetricBuckets: (request: MetricBucketsRequest) => {
        calls.push(request)
        return provider.getMetricBuckets(request)
      },
    }
    const store = new MetricBucketStore(source, { debounceMs: 0 })
    const keys = lengths.map((_, index) => `k${index}`)
    const done = new Promise<ChartState>((resolve) => {
      const chart = store.subscribe((state) => {
        if (state.plan && !state.loading) resolve(state)
      })
      chart.request({ modelIds: ['rev2', 'rev3'], keys, bucketBudget: 300 })
    })
    const state = await done

    expect(calls.map((call) => [call.modelIds, call.keys])).toEqual([
      [['rev2'], keys],
      [['rev3'], keys],
    ])
    for (const series of state.series) {
      expectSameBuckets(
        series.buckets,
        oracleBuckets(points, series.key, series.level),
        `${series.modelId} ${series.key}`,
      )
    }
    expect(state.series).toHaveLength(10)
  })
})

describe('legacy metric rows that cannot be bucketed', () => {
  // Released SDKs stored numpy integers as BLOB steps, floats as REAL steps and odd keys.
  const LEGACY_ROWS = `
    INSERT INTO dynamic_metrics (key, value, step) VALUES
      ('loss', 0.5, X'0500000000000000'), ('loss', 0.7, 2.5), (X'6b', 0.1, 3),
      ('loss', 0.2, NULL), (NULL, 0.3, 4);
  `
  const points: MetricPoint[] = Array.from({ length: 40 }, (_, step) => ({
    key: 'loss',
    step,
    value: 1 / (step + 1),
  }))

  it('are left out of catalog and buckets, counted in the status unless the step is REAL, kept by the old series', async () => {
    const provider = await providerFor([
      { modelId: 'legacy', db: await revision2Database(points, LEGACY_ROWS), zip: true },
    ])

    const [catalog] = await provider.getMetricCatalogs()
    expect(valueOf(catalog)).toMatchObject({
      skipped_rows: 4,
      metrics: legacyCatalog(oracleCatalog(points)),
    })
    const [buckets] = await provider.getMetricBuckets({ keys: ['loss', 'k'], level: 1 })
    expectSameBuckets(
      seriesOf(valueOf(buckets), 'loss').buckets,
      oracleBuckets(points, 'loss', 1),
      'legacy',
    )
    expect(seriesOf(valueOf(buckets), 'k').buckets).toEqual([])
    expect(await provider.getExperimentStatuses()).toEqual([
      expect.objectContaining({ modelId: 'legacy', skippedMetricRows: 4, error: null }),
    ])
    const [series] = await provider.getDynamicMetricData('loss')
    expect(series?.x).toContain(2.5)
  })
})

describe('fractional REAL steps of revisions 0-2', () => {
  const integerPoints: MetricPoint[] = ['frac', 'plain'].flatMap((key) =>
    Array.from({ length: 6 }, (_, step) => ({ key, step, value: step })),
  )
  const FRACTIONAL_ROWS = `
    INSERT INTO dynamic_metrics (key, value, step) VALUES
      ('frac', 9.0, -2.5), ('frac', 9.0, 1.5), ('frac', 9.0, 7.5);
  `
  const ranges: [number | null, number | null, number][] = [
    [null, null, 3],
    [null, 2, 2],
    [0, null, 2],
    [0, 5, 1],
    [2, 5, 0],
    [1, 2, 1],
    [-3, 8, 3],
    [-2, 0, 0],
  ]

  it('are counted per series in the requested range, the buckets unchanged', async () => {
    const provider = await providerFor([
      { modelId: 'rev2', db: await revision2Database(integerPoints, FRACTIONAL_ROWS) },
      { modelId: 'rev3', db: await revision3Database(integerPoints) },
    ])
    for (const level of [0, 1, 2, 31]) {
      for (const [start, end, fractional] of ranges) {
        const results = await provider.getMetricBuckets({
          keys: ['frac', 'plain', 'missing'],
          start_step: start,
          end_step: end,
          level,
        })
        const [rev2, rev3] = results.map(valueOf)
        const label = `level ${level} [${start}, ${end}]`
        const skipped = (response: MetricBucketsResponse) =>
          response.series.map((series) => series.skipped_rows)
        expect(skipped(rev2!), label).toEqual([fractional, 0, 0])
        expect(skipped(rev3!), label).toEqual([0, 0, 0])
        for (const key of ['frac', 'plain']) {
          const expected = oracleBuckets(integerPoints, key, level, start, end)
          expectSameBuckets(seriesOf(rev2!, key).buckets, expected, `${key} ${label}`)
        }
      }
    }
    const [inverted] = await provider.getMetricBuckets({
      modelIds: ['rev2'],
      keys: ['frac'],
      start_step: 7,
      end_step: 1,
      level: 0,
    })
    expect(seriesOf(valueOf(inverted), 'frac').skipped_rows).toBe(0)
  })

  // At level 0 a key's scan stops after 20,001 rows; with fractional steps among them the
  // integer buckets come from the integer-only scan.
  const denseSteps = (key: string, length: number): MetricPoint[] =>
    Array.from({ length }, (_, step) => ({ key, step, value: step }))

  it('draw a series whose fractional steps fill the row limit from its integer steps', async () => {
    const epochs = denseSteps('epochs', 101)
    // 25,000 fractional steps epoch + n/251 between the epochs 0..100.
    const batches = `
      WITH RECURSIVE n(i) AS (SELECT 0 UNION ALL SELECT i + 1 FROM n WHERE i < 24999)
      INSERT INTO dynamic_metrics (key, value, step)
      SELECT 'epochs', 1.0, (i % 100) + (i / 100 + 1) / 251.0 FROM n;
    `
    const provider = await providerFor([
      { modelId: 'rev2', db: await revision2Database(epochs, batches) },
    ])
    const series = seriesOf(
      valueOf((await provider.getMetricBuckets({ keys: ['epochs'], level: 0 }))[0]),
      'epochs',
    )

    expect(series.skipped_rows).toBeGreaterThan(0)
    expectSameBuckets(series.buckets, oracleBuckets(epochs, 'epochs', 0), 'epochs')
  })

  it('draw an integer series the cap holds next to one fractional step', async () => {
    const many = denseSteps('dense', 20_000)
    const provider = await providerFor([
      {
        modelId: 'rev2',
        db: await revision2Database(
          many,
          "INSERT INTO dynamic_metrics (key, value, step) VALUES ('dense', 1.0, 0.5);",
        ),
      },
    ])
    const [drawn] = await provider.getMetricBuckets({ keys: ['dense'], level: 0 })
    expect(seriesOf(valueOf(drawn), 'dense').skipped_rows).toBe(1)
    expectSameBuckets(
      seriesOf(valueOf(drawn), 'dense').buckets,
      oracleBuckets(many, 'dense', 0),
      'dense',
    )
    const [fits] = await provider.getMetricBuckets({ keys: ['dense'], level: 0, end_step: 9 })
    expect(seriesOf(valueOf(fits), 'dense')).toMatchObject({ skipped_rows: 1 })
    expect(seriesOf(valueOf(fits), 'dense').buckets).toHaveLength(10)
  })

  it('still refuse a series with more integer buckets than the cap', async () => {
    const provider = await providerFor([
      {
        modelId: 'rev2',
        db: await revision2Database(
          denseSteps('dense', 20_001),
          "INSERT INTO dynamic_metrics (key, value, step) VALUES ('dense', 1.0, 0.5);",
        ),
      },
    ])
    const [refused] = await provider.getMetricBuckets({ keys: ['dense'], level: 0 })
    expect(refused).toMatchObject({ ok: false, error: { code: TOO_MANY_BUCKETS } })
  })
})

describe('bucket request validation', () => {
  it('rejects a level outside 0..31 and returns nothing for an inverted range', async () => {
    const points = generatedMetrics(3)
    const provider = await providerFor([{ modelId: 'new', db: await revision3Database(points) }])

    for (const level of [-1, 32, 2.5]) {
      const [result] = await provider.getMetricBuckets({ keys: ['loss'], level })
      expect(result).toMatchObject({ ok: false, error: { code: INVALID_LEVEL } })
    }
    const [top] = await provider.getMetricBuckets({ keys: ['loss'], level: 31 })
    expect(seriesOf(valueOf(top), 'loss').buckets).toHaveLength(1)
    const [inverted] = await provider.getMetricBuckets({
      keys: ['loss'],
      start_step: 10,
      end_step: 9,
      level: 0,
    })
    expect(seriesOf(valueOf(inverted), 'loss')).toMatchObject({ first_step: 0, buckets: [] })
  })
})

describe('an experiment whose snapshot could not be fetched', () => {
  it('is reported by its status and results while the others open', async () => {
    const points = generatedMetrics(3)
    const error = { code: READ_FAILED, message: 'The download failed' }
    const provider = new ExperimentSnapshotDatabaseProvider()
    const failures = await provider.init({
      modelsInfo: [
        { modelId: 'missing', error },
        {
          modelId: 'current',
          source: { kind: 'raw', buffer: rawBuffer(await revision3Database(points)) },
        },
      ],
    })

    expect(failures).toEqual([{ modelId: 'missing', error }])
    const [missing, current] = await provider.getMetricCatalogs()
    expect(missing).toEqual({ modelId: 'missing', ok: false, error })
    expect(valueOf(current).metrics).toEqual(oracleCatalog(points))
    const statuses = await provider.getExperimentStatuses()
    expect(statuses.map((status) => [status.modelId, status.error])).toEqual([
      ['missing', error],
      ['current', null],
    ])
  })
})

describe('reader rules of section 3', () => {
  const points = generatedMetrics(11)

  it('refuses only the experiment whose min_reader_revision is too new', async () => {
    const provider = await providerFor([
      { modelId: 'future', db: await revision3Database(points, { minReaderRevision: 6 }) },
      { modelId: 'current', db: await revision3Database(points) },
    ])

    const [future, current] = await provider.getMetricCatalogs()
    expect(future).toMatchObject({
      modelId: 'future',
      ok: false,
      error: { code: NEEDS_NEWER_READER },
    })
    expect(valueOf(current).metrics).toEqual(oracleCatalog(points))
    const [futureBuckets, currentBuckets] = await provider.getMetricBuckets({
      keys: ['loss'],
      level: 5,
    })
    expect(futureBuckets).toMatchObject({ ok: false, error: { code: NEEDS_NEWER_READER } })
    expect(currentBuckets).toMatchObject({ ok: true })
    expect((await provider.getDynamicMetricsNames()).sort()).toEqual(GENERATED_KEYS)
    expect(await provider.getExperimentStatuses()).toEqual([
      {
        modelId: 'future',
        revision: 3,
        transport: 'raw-full',
        transportFallback: null,
        unknownNewerRevision: false,
        skippedMetricRows: null,
        error: { code: NEEDS_NEWER_READER, message: expect.stringMatching(/revision 6/) },
      },
      {
        modelId: 'current',
        revision: 3,
        transport: 'raw-full',
        transportFallback: null,
        unknownNewerRevision: false,
        skippedMetricRows: 0,
        error: null,
      },
    ])
  })

  it('reads an unknown newer revision whose minimum is satisfied and flags it', async () => {
    const provider = await providerFor([
      { modelId: 'newer', db: await revision3Database(points, { revision: 6 }) },
    ])

    const [catalog] = await provider.getMetricCatalogs()
    expect(valueOf(catalog)).toMatchObject({ revision: 6, bucket_max_level: 12 })
    const [buckets] = await provider.getMetricBuckets({ keys: ['loss'], level: 6 })
    expectSameBuckets(
      seriesOf(valueOf(buckets), 'loss').buckets,
      oracleBuckets(points, 'loss', 6),
      'newer',
    )
    expect(await provider.getExperimentStatuses()).toEqual([
      expect.objectContaining({ revision: 6, unknownNewerRevision: true, error: null }),
    ])
  })
})

describe('mixed-generation comparison through the real provider', () => {
  it('aligns an old zipped fixture and a revision 3 database at one level', async () => {
    const archive = readFixtureTar('d_sdk_0_5_0')
    const [offset, size] = indexTar(archive)['exp.db.zip']!
    const old = new ExperimentSnapshotDatabaseProvider()
    await old.init({
      modelsInfo: [{ modelId: 'old', buffer: archive.slice(offset, offset + size).buffer }],
    })
    const [history] = await old.getDynamicMetricData('train_loss')
    const points: MetricPoint[] = history!.x.map((step, index) => ({
      key: 'train_loss',
      step,
      value: history!.y[index] ?? null,
    }))
    const provider = new ExperimentSnapshotDatabaseProvider()
    await provider.init({
      modelsInfo: [
        { modelId: 'old', buffer: archive.slice(offset, offset + size).buffer },
        {
          modelId: 'new',
          source: { kind: 'raw', buffer: rawBuffer(await revision3Database(points)) },
        },
      ],
    })

    const [oldResult, newResult] = await provider.getMetricBuckets({
      keys: ['train_loss'],
      start_step: 5,
      end_step: 30,
      level: 1,
    })
    const oldSeries = seriesOf(valueOf(oldResult), 'train_loss')
    const newSeries = seriesOf(valueOf(newResult), 'train_loss')
    expect(oldSeries.buckets.map((bucket) => bucket.bucket)).toEqual([1, 2, 3, 4, 5, 6, 7])
    expectSameBuckets(
      newSeries.buckets,
      oldSeries.buckets.map((bucket) => ({
        ...bucket,
        sumAbs: Math.abs(bucket.sum ?? 0),
      })),
      'mixed',
    )
  })
})

describe('snapshot media', () => {
  it('reads named items at exact steps from zipped and raw snapshots, alongside older runs', async () => {
    const db = await revision2Database(
      [],
      `
      CREATE TABLE media_keys (id INTEGER PRIMARY KEY, key TEXT UNIQUE, kind TEXT);
      CREATE TABLE media_items (media_id INTEGER, step INTEGER, item TEXT, file_path TEXT, size INTEGER, logged_ms INTEGER, PRIMARY KEY (media_id,step,item));
      INSERT INTO media_keys VALUES (1,'samples/frame','image'),(2,'clip','audio');
      INSERT INTO media_items VALUES (1,400,'a','_media/panels/a.png',5,1000),(1,300,'b','_media/panels/b.png',6,NULL),(2,0,'','_media/panels/c.wav',7,NULL);
    `,
    )
    const provider = await providerFor([
      { modelId: 'raw', db },
      { modelId: 'old', db: await revision2Database([]) },
      { modelId: 'zip', db, zip: true },
    ])
    const catalogs = await provider.getMetricCatalogs()
    expect(valueOf(catalogs[0]).media).toEqual([
      { position: 1, key: 'samples/frame', kind: 'image' },
      { position: 2, key: 'clip', kind: 'audio' },
    ])
    expect(valueOf(catalogs[1]).media).toBeUndefined()
    const result = await provider.getMediaItems('samples/frame', ['raw', 'old', 'zip'])
    expect(valueOf(result[0])).toEqual([
      { item: 'b', step: 300, file_path: '_media/panels/b.png', size: 6, logged_ms: null },
      { item: 'a', step: 400, file_path: '_media/panels/a.png', size: 5, logged_ms: 1000 },
    ])
    expect(valueOf(result[1])).toEqual([])
    expect(valueOf(result[2])).toEqual(valueOf(result[0]))
    expect(valueOf((await provider.getMediaItems("' OR 1=1", ['zip']))[0])).toEqual([])
  })
})

it('reads ordered distributions from raw and zipped snapshots and rejects malformed counts', async () => {
  const db = await revision2Database(
    [],
    `
    CREATE TABLE distribution_keys (id INTEGER PRIMARY KEY, key TEXT UNIQUE);
    CREATE TABLE distribution_points (distribution_id INTEGER, step INTEGER, min REAL, max REAL, counts TEXT, nan_count INTEGER, inf_count INTEGER, logged_ms INTEGER, PRIMARY KEY(distribution_id,step));
    INSERT INTO distribution_keys VALUES (1,'weights/x'),(2,'bad');
    INSERT INTO distribution_points VALUES (1,10,NULL,NULL,'[0,0]',2,1,NULL),(1,3,-2,4,'[2,3]',0,0,17),(2,0,0,1,'[-1,2]',0,0,0);
  `,
  )
  const provider = await providerFor([
    { modelId: 'raw', db },
    { modelId: 'zip', db, zip: true },
    { modelId: 'old', db: await revision2Database([]) },
  ])
  const catalogs = await provider.getMetricCatalogs()
  expect(valueOf(catalogs[0]).distributions).toEqual([
    { position: 1, key: 'weights/x' },
    { position: 2, key: 'bad' },
  ])
  expect(valueOf(catalogs[2]).distributions).toBeUndefined()
  const results = await provider.getDistributionPoints('weights/x', ['raw', 'zip', 'old'])
  expect(valueOf(results[0])).toEqual([
    { step: 3, min: -2, max: 4, counts: [2, 3], nan_count: 0, inf_count: 0, logged_ms: 17 },
    { step: 10, min: null, max: null, counts: [0, 0], nan_count: 2, inf_count: 1, logged_ms: null },
  ])
  expect(valueOf(results[1])).toEqual(valueOf(results[0]))
  expect(valueOf(results[2])).toEqual([])
  expect((await provider.getDistributionPoints('bad', ['raw']))[0]?.ok).toBe(false)
})

it('reads checkpoint paths without a local file check and removes both gaps in a re-run chain', async () => {
  const db = await revision2Database(
    [],
    `
    INSERT INTO exp_schema_migrations (version) VALUES (3), (4), (5);
    CREATE TABLE checkpoints (step INTEGER PRIMARY KEY, path TEXT, size INTEGER, format TEXT, logged_ms INTEGER);
    INSERT INTO checkpoints VALUES (9, 'bucket://state', NULL, NULL, 10100), (6, 'saved.pt', 42, 'torch', 10015);
    CREATE TABLE experiment_info (key TEXT, value TEXT);
    INSERT INTO experiment_info VALUES ('rerun_of_id', 'b'), ('rerun_of_name', 'Second'),
      ('rerun_step', '5'), ('start_ms', '10000'), ('rerun_origin_ms', '1000'),
      ('rerun_time_shift_ms', '7800'), ('rerun_previous_shifts', '[[2,1000]]');
    CREATE TABLE metric_keys (id INTEGER PRIMARY KEY, key TEXT);
    INSERT INTO metric_keys VALUES (1,'loss'), (2,'system/cpu');
    CREATE TABLE metric_points (metric_id INTEGER, step INTEGER, value REAL, logged_ms INTEGER);
    INSERT INTO metric_points VALUES (1, 0, 3, 1010), (1, 3, 2, 2110), (1, 6, 1, 10010), (2, 0, 9, 10005);
  `,
  )
  const instance = await providerFor([
    { modelId: 'raw', db },
    { modelId: 'zip', db, zip: true },
  ])
  for (const result of await instance.getMetricCatalogs()) {
    const catalog = valueOf(result)
    expect(catalog.rerun).toMatchObject({ name: 'Second', step: 5, copied_ms: { loss: 110 } })
    expect(catalog.checkpoints).toEqual([
      { step: 6, path: 'saved.pt', size: 42, format: 'torch', logged_ms: 10015 },
      { step: 9, path: 'bucket://state', size: null, format: null, logged_ms: 10100 },
    ])
  }
  for (const result of await instance.getMetricBuckets({
    keys: ['loss', 'system/cpu'],
    level: 0,
    include_time: true,
  })) {
    const data = valueOf(result)
    expect(seriesOf(data, 'loss').buckets.map((b) => b.last_logged_ms! - b.start_ms!)).toEqual([
      10, 110, 210,
    ])
    expect(seriesOf(data, 'system/cpu').buckets[0]).toMatchObject({
      start_ms: 10000,
      last_logged_ms: 10005,
    })
  }
})
