import { ModelDownloader, type DownloadUrlSource } from '@/lib/bucket-service'
import { describe, it, expect, vi } from 'vitest'

vi.mock('@fnnx-ai/web', () => ({ Model: class {} }))
vi.mock('@fnnx-ai/common/dist/interfaces', () => ({}))
vi.mock('@/helpers/helpers', () => ({
  fixNumber: vi.fn(),
  getFormattedMetric: vi.fn(),
  toPercent: vi.fn(),
}))

import { FnnxService } from '../FnnxService'
import type { FileIndex } from '@/lib/api/artifacts/interfaces'

describe('FnnxService.findHtmlCard', () => {
  it('returns the key for a dataset_card.zip path', () => {
    const datasetCardPath =
      'meta_artifacts/dataforce.studio~c~~c~dataset_card~c~v1~~et~~abc123/dataset_card.zip'
    const fileIndex: FileIndex = {
      [datasetCardPath]: [0, 100],
    }
    expect(FnnxService.findHtmlCard(fileIndex)).toBe(datasetCardPath)
  })

  it('returns the key for a model_card.zip path (no regression)', () => {
    const modelCardPath =
      'meta_artifacts/dataforce.studio~c~~c~model_card~c~v1~~et~~abc123/model_card.zip'
    const fileIndex: FileIndex = {
      [modelCardPath]: [0, 100],
    }
    expect(FnnxService.findHtmlCard(fileIndex)).toBe(modelCardPath)
  })

  it('returns undefined when file_index has no matching entry', () => {
    const fileIndex: FileIndex = {
      'some/other/file.txt': [0, 50],
      'meta.json': [50, 100],
    }
    expect(FnnxService.findHtmlCard(fileIndex)).toBeUndefined()
  })

  it('returns the key for a legacy card.zip path', () => {
    const fileIndex: FileIndex = {
      'card.zip': [0, 100],
    }
    expect(FnnxService.findHtmlCard(fileIndex)).toBe('card.zip')
  })
})

describe('FnnxService.hasAttachments', () => {
  it('returns true when the attachments index contains files', () => {
    const fileIndex: FileIndex = {
      'attachments/report.pdf': [0, 42],
    }

    expect(FnnxService.hasAttachments(fileIndex)).toBe(true)
  })

  it('returns false when the attachments index is empty', () => {
    expect(FnnxService.hasAttachments({})).toBe(false)
  })

  it('ignores directory entries', () => {
    expect(FnnxService.hasAttachments({ 'attachments/': [0, 512] })).toBe(false)
  })

  it('ignores zero-byte files', () => {
    expect(FnnxService.hasAttachments({ 'attachments/empty.txt': [0, 0] })).toBe(false)
  })

  it('returns true when usable files appear beside ignored entries', () => {
    const fileIndex: FileIndex = {
      'attachments/': [0, 512],
      'attachments/empty.txt': [512, 0],
      'attachments/report.pdf': [512, 42],
    }

    expect(FnnxService.hasAttachments(fileIndex)).toBe(true)
  })
})

describe('FnnxService.isValidAttachmentsIndex', () => {
  it('accepts file ranges contained by the attachment archive', () => {
    expect(
      FnnxService.isValidAttachmentsIndex(
        {
          'attachments/': [0, 0],
          'attachments/report.pdf': [512, 42],
        },
        1024,
      ),
    ).toBe(true)
  })

  it.each([
    null,
    [],
    { 'attachments/report.pdf': null },
    { 'attachments/report.pdf': [-1, 42] },
    { 'attachments/report.pdf': [0, -1] },
    { 'attachments/report.pdf': [900, 200] },
    { 'attachments/report.pdf': ['0', 42] },
  ])('rejects malformed or out-of-bounds index content', (value) => {
    expect(FnnxService.isValidAttachmentsIndex(value, 1024)).toBe(false)
  })
})

describe('FnnxService experiment snapshot members', () => {
  const prefix = (version: string) =>
    `meta_artifacts/dataforce.studio~c~~c~experiment_snapshot~c~${version}~~et~~3222e858337342f6`
  const index = (...names: string[]): FileIndex =>
    Object.fromEntries(names.map((name) => [name, [0, 1]]))

  it.each([
    ['exp.db.zip'],
    ['exp.db'],
    [`${prefix('v1')}/exp.db.zip`],
    [`${prefix('v2')}/exp.db`],
    [`${prefix('v2')}/exp.db.zip`],
  ])('finds the snapshot DB member %s', (name) => {
    expect(FnnxService.findExperimentSnapshotArchiveName(index('manifest.json', name))).toBe(name)
  })

  it.each([
    ['nested/exp.db'],
    ['exp.db-wal'],
    [`${prefix('v3')}/exp.db`],
    ['meta_artifacts/other~c~v2~~et~~1/exp.db'],
  ])('ignores %s', (name) => {
    expect(FnnxService.findExperimentSnapshotArchiveName(index(name))).toBeUndefined()
  })

  it('finds attachments under the v1 and v2 snapshot prefixes', () => {
    for (const version of ['v1', 'v2']) {
      const files = index(
        `${prefix(version)}/attachments.tar`,
        `${prefix(version)}/attachments.index.json`,
      )
      expect(FnnxService.findAttachmentsTarPath(files)).toBe(`${prefix(version)}/attachments.tar`)
      expect(FnnxService.findAttachmentsIndexPath(files)).toBe(
        `${prefix(version)}/attachments.index.json`,
      )
    }
  })
})

describe('reading a tagged model summary', () => {
  const layer = {
    name: 'weight',
    shape: [2],
    parameters: 2,
    mean: 0,
    std: 1,
    min: -1,
    max: 1,
    counts: [1, 1],
  }
  const summary = { layers: [layer] }
  const tag = 'luml.ai::weights_summary:v1'
  const path = 'meta_artifacts/selected/weights_summary.json'
  const index: FileIndex = {
    'meta.json': [0, 10],
    'meta-z.json': [10, 10],
    'meta-a.json': [20, 10],
    [path]: [30, 10],
    'meta_artifacts/other/weights_summary.json': [40, 10],
    'model.pt': [50, 50],
  }
  async function read(files: Record<string, unknown>, fileIndex = index) {
    const downloader = new ModelDownloader({} as DownloadUrlSource)
    const calls: string[] = []
    vi.spyOn(downloader, 'getFileFromBucket').mockImplementation(async (_, name) => {
      calls.push(name)
      return files[name]
    })
    const result = await FnnxService.readWeightsSummary(
      downloader,
      fileIndex,
      100,
      new AbortController().signal,
    )
    return { calls, result }
  }

  it('reads only metadata and the last tagged summary, even with opaque IDs', async () => {
    const { calls, result } = await read({
      'meta.json': [{ id: 'old', producer_tags: [tag] }],
      'meta-z.json': [
        { id: 'old', producer_tags: [tag] },
        { id: 'selected', producer_tags: ['extra', tag] },
        { id: 'other', producer_tags: ['extra'] },
        { id: '../model', producer_tags: [tag] },
      ],
      [path]: summary,
    })
    expect(result).toEqual(summary)
    expect(calls).toEqual(['meta-z.json', path])
  })

  it('selects graph and summary tags independently without reading the model', async () => {
    const graphPath = 'meta_artifacts/opaque/model_graph.json'
    const graphIndex: FileIndex = { ...index, [graphPath]: [40, 10] }
    const graph = {
      nodes: [
        { id: 'x', type: 'input' },
        { id: 'y', type: 'Linear', module: '' },
      ],
      edges: [{ from: 'x', to: 'y', shape: [2, 1] }],
      modules: { '': 'Linear' },
    }
    const graphTag = 'luml.ai::model_graph:v1'
    const files = {
      'meta-z.json': [{ id: 'selected', producer_tags: [tag] }],
      'meta.json': [{ id: 'opaque', producer_tags: [graphTag] }],
      [graphPath]: graph,
      [path]: summary,
    }
    const { calls, result } = await read(files, graphIndex)
    expect(result).toEqual({ ...summary, graph })
    expect(calls).not.toContain('model.pt')
    expect((await read({ ...files, 'meta.json': [] }, graphIndex)).calls).not.toContain(graphPath)
    expect((await read(files, { ...graphIndex, [graphPath]: [99, 2] })).calls).not.toContain(
      graphPath,
    )
    for (const damaged of [
      null,
      { ...graph, nodes: [graph.nodes[0], graph.nodes[0]] },
      { ...graph, edges: [{ from: 'missing', to: 'x' }] },
      { ...graph, edges: [{ from: 'x', to: 'y', shape: [-1] }] },
      { ...graph, modules: { x: 1 } },
    ]) {
      expect((await read({ ...files, [graphPath]: damaged }, graphIndex)).result).toEqual(summary)
    }
  })

  it('ignores a file without a tag and rejects invalid members and ranges', async () => {
    expect((await read({ [path]: summary })).calls).not.toContain(path)
    const files = { 'meta.json': [{ id: 'selected', producer_tags: [tag] }], [path]: summary }
    expect((await read(files)).result).toEqual(summary)
    expect((await read(files, { ...index, [path]: [98, 10] })).calls).not.toContain(path)
    expect(
      (await read({ ...files, [path]: { layers: [{ ...layer, counts: [-1] }] } })).result,
    ).toBeUndefined()
  })
})
