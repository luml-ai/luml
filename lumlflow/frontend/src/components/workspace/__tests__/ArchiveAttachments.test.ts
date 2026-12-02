import { flushPromises, mount } from '@vue/test-utils'
import { afterEach, beforeEach, describe, expect, it, vi } from 'vitest'
import { ArchiveChangedError } from '@/api/slices/workspace/workspace.api'
import ArchiveAttachments from '../ArchiveAttachments.vue'

const harness = vi.hoisted(() => ({
  fileUrl: vi.fn(),
  slice: vi.fn(),
  downloader: undefined as
    | undefined
    | { readRange(start: number, end: number): Promise<ArrayBuffer> },
}))

vi.mock('@/api/slices/workspace/workspace.api', async (importOriginal) => ({
  ...(await importOriginal<typeof import('@/api/slices/workspace/workspace.api')>()),
  workspaceApi: { fileUrl: harness.fileUrl },
}))
vi.mock('@luml/attachments', () => ({
  ModelAttachments: { render: () => null },
  urlPreviewBytes: async () => ({ byteLength: 1024, slice: harness.slice }),
  TarAttachmentsProvider: class {
    constructor(options: { downloader: typeof harness.downloader }) {
      harness.downloader = options.downloader
    }
    async init() {}
    isEmpty() {
      return false
    }
  },
}))
vi.mock('primevue', () => ({ Skeleton: { render: () => null } }))

const FILES = [
  { name: 'attachments.tar', size: 1024 },
  { name: 'attachments.index.json', size: 20 },
]

function mountAttachments() {
  return mount(ArchiveAttachments, {
    props: { path: '/work/run.luml', files: FILES, version: 'v1' },
  })
}

describe('ArchiveAttachments', () => {
  beforeEach(() => {
    harness.fileUrl.mockResolvedValue('/member?v=v1')
    vi.stubGlobal(
      'fetch',
      vi.fn().mockResolvedValue(new Response(JSON.stringify({ 'a.txt': [0, 4] }))),
    )
  })

  afterEach(() => {
    vi.clearAllMocks()
    vi.unstubAllGlobals()
  })

  it('binds the index and the attachment reads to the version opened', async () => {
    const wrapper = mountAttachments()
    await flushPromises()
    harness.slice.mockResolvedValue(new ArrayBuffer(4))
    await harness.downloader!.readRange(0, 4)
    expect(harness.fileUrl).toHaveBeenCalledWith('/work/run.luml', 'attachments.index.json', 'v1')
    expect(wrapper.emitted('changed')).toBeUndefined()
  })

  it('reports a replaced archive when its index is refused', async () => {
    vi.stubGlobal('fetch', vi.fn().mockResolvedValue(new Response(null, { status: 409 })))
    const wrapper = mountAttachments()
    await flushPromises()
    expect(wrapper.emitted('changed')).toHaveLength(1)
  })

  it('reports a replaced archive when an attachment read is refused', async () => {
    const wrapper = mountAttachments()
    await flushPromises()
    harness.slice.mockRejectedValue(new Error('Could not read the requested file range'))
    harness.fileUrl.mockRejectedValue(new ArchiveChangedError())
    await expect(harness.downloader!.readRange(0, 4)).rejects.toBeInstanceOf(ArchiveChangedError)
    expect(wrapper.emitted('changed')).toHaveLength(1)
  })

  it('keeps any other read failure as it is', async () => {
    const wrapper = mountAttachments()
    await flushPromises()
    harness.slice.mockRejectedValue(new Error('Could not read the requested file range'))
    await expect(harness.downloader!.readRange(0, 4)).rejects.toThrow(
      'Could not read the requested file range',
    )
    expect(wrapper.emitted('changed')).toBeUndefined()
  })
})
