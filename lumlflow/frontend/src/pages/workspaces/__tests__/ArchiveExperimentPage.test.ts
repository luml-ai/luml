import { flushPromises, mount } from '@vue/test-utils'
import { h } from 'vue'
import { afterEach, beforeEach, describe, expect, it, vi } from 'vitest'
import { ArchiveChangedError } from '@/api/slices/workspace/workspace.api'
import ArchiveExperimentPage from '../ArchiveExperimentPage.vue'

interface SourceUrls {
  get: () => Promise<string>
  renew: () => Promise<string>
}

const harness = vi.hoisted(() => ({
  inspectFile: vi.fn(),
  fileUrl: vi.fn(),
  proxies: [] as {
    sourceUrls: SourceUrls
    terminate: ReturnType<typeof vi.fn>
    getLoggedParameters: () => Promise<unknown>
  }[],
}))

vi.mock('@/api/slices/workspace/workspace.api', async (importOriginal) => ({
  ...(await importOriginal<typeof import('@/api/slices/workspace/workspace.api')>()),
  workspaceApi: { inspectFile: harness.inspectFile, fileUrl: harness.fileUrl },
}))
vi.mock('@luml/experiments', () => {
  const stub = { render: () => null }
  /** As the real proxy: every call first looks up the current URL, and keeps the old on failure. */
  class ExperimentSnapshotWorkerProxy {
    readonly sourceUrls: SourceUrls
    readonly terminate = vi.fn()
    constructor(_worker: unknown, options: { sourceUrls: SourceUrls }) {
      this.sourceUrls = options.sourceUrls
      harness.proxies.push(this)
    }
    async init() {}
    async getExperimentStatuses() {
      return [{}]
    }
    async getLoggedParameters() {
      await this.sourceUrls.get().catch(() => undefined)
      return []
    }
  }
  return {
    ExperimentSnapshotWorkerProxy,
    MarkdownRendererKey: Symbol('markdown'),
    provideTheme: vi.fn(),
    useAnnotationsStore: () => ({ disallowEdit: vi.fn() }),
    useDynamicMetricsStore: () => ({ loading: false, catalogs: null, metricsNames: [] }),
    useEvalsStore: () => ({ reset: vi.fn(), resetProvider: vi.fn(), setProvider: vi.fn() }),
    ExperimentPanels: stub,
    EvalsDatasetsList: stub,
    ExperimentStatusNotices: stub,
    TraceDialog: stub,
    TracesDialog: stub,
    TracesWrapper: stub,
  }
})
vi.mock('@luml/attachments', () => ({ renderMarkdown: vi.fn() }))
vi.mock('vue-router', () => ({ useRouter: () => ({ push: vi.fn() }) }))
vi.mock('@/store/theme', () => ({ useThemeStore: () => ({ theme: 'light' }) }))
vi.mock('primevue', () => ({
  Button: {
    props: ['label'],
    emits: ['click'],
    setup:
      (props: { label: string }, { emit }: { emit: (event: 'click') => void }) =>
      () =>
        h('button', { onClick: () => emit('click') }, props.label),
  },
  Card: { render: () => null },
  Message: {
    setup:
      (_: unknown, { slots }: { slots: { default?: () => unknown } }) =>
      () =>
        h('div', slots.default?.() as never),
  },
  Skeleton: { render: () => h('div', 'loading') },
}))
vi.mock('@/components/workspace/ArchiveAttachments.vue', () => ({
  default: { render: () => null },
}))
vi.mock('@/components/workspace/WorkspacePath.vue', () => ({ default: { render: () => null } }))
vi.mock('@/components/experiments/details/DetailsTabs.vue', () => ({
  default: { render: () => null },
}))
vi.mock('@/table-cards/ParametersCard.vue', () => ({ default: { render: () => null } }))

const CHANGED = 'This archive has changed since it was opened.'

describe('ArchiveExperimentPage', () => {
  beforeEach(() => {
    harness.proxies.length = 0
    vi.stubGlobal('Worker', class {})
    harness.inspectFile.mockResolvedValue({
      kind: 'experiment',
      manifest: { name: 'Weather' },
      files: [{ name: 'exp.db', size: 4096 }],
      version: 'v1',
    })
    harness.fileUrl.mockResolvedValue('/api/flow/file/entry?v=v1')
  })

  afterEach(() => {
    vi.clearAllMocks()
    vi.unstubAllGlobals()
  })

  it('binds every database URL to the version inspected', async () => {
    const wrapper = mount(ArchiveExperimentPage, { props: { path: '/work/run.luml' } })
    await flushPromises()
    expect(wrapper.text()).toContain('Weather')
    await harness.proxies[0]!.sourceUrls.renew()
    for (const call of harness.fileUrl.mock.calls) {
      expect(call).toEqual(['/work/run.luml', 'exp.db', 'v1'])
    }
    expect(wrapper.text()).not.toContain(CHANGED)
  })

  it('drops the snapshot and offers a reload once the archive is replaced', async () => {
    const wrapper = mount(ArchiveExperimentPage, { props: { path: '/work/run.luml' } })
    await flushPromises()
    const [opened] = harness.proxies

    harness.fileUrl.mockRejectedValue(new ArchiveChangedError())
    await opened!.getLoggedParameters()
    await flushPromises()

    expect(opened!.terminate).toHaveBeenCalled()
    expect(wrapper.text()).toContain(CHANGED)
    expect(wrapper.text()).not.toContain('Weather')

    harness.fileUrl.mockResolvedValue('/api/flow/file/entry?v=v2')
    harness.inspectFile.mockResolvedValue({
      kind: 'experiment',
      manifest: { name: 'Weather v2' },
      files: [{ name: 'exp.db', size: 8192 }],
      version: 'v2',
    })
    await wrapper.get('button').trigger('click')
    await flushPromises()

    expect(harness.inspectFile).toHaveBeenCalledTimes(2)
    expect(harness.proxies).toHaveLength(2)
    expect(harness.fileUrl).toHaveBeenLastCalledWith('/work/run.luml', 'exp.db', 'v2')
    expect(wrapper.text()).toContain('Weather v2')
    expect(wrapper.text()).not.toContain(CHANGED)
  })
})
