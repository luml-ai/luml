import { createPinia, setActivePinia } from 'pinia'
import { enableAutoUnmount, flushPromises, shallowMount } from '@vue/test-utils'
import { afterEach, assert, beforeEach, describe, expect, it, vi } from 'vitest'
import axios from 'axios'
import { LuiButton } from '@luml/lui'
import type { ExperimentSnapshotProvider } from '@luml/experiments'
import { ArtifactStatusEnum, ArtifactTypeEnum, type Artifact } from '@/lib/api/artifacts/interfaces'
import { FNNX_PRODUCER_TAGS_MANIFEST_ENUM } from '@/lib/fnnx/FnnxService'
import ArtifactPage from '../index.vue'
import { useArtifactsStore } from '@/stores/artifacts'

enableAutoUnmount(afterEach)

const apiMocks = vi.hoisted(() => ({
  getArtifact: vi.fn(),
  getDownloadUrl: vi.fn(),
}))

const datasetsReset = vi.hoisted(() => vi.fn())
const addToast = vi.hoisted(() => vi.fn())

const routerHarness = vi.hoisted(() => ({
  route: null as null | {
    name: string
    params: Record<string, string>
  },
  replace: vi.fn(),
  push: vi.fn(),
}))

vi.mock('@/lib/api', () => ({
  api: {
    artifacts: {
      getById: apiMocks.getArtifact,
      getDownloadUrl: apiMocks.getDownloadUrl,
    },
  },
}))

vi.mock('axios', () => ({
  default: {
    get: vi.fn(),
    delete: vi.fn(),
  },
}))

vi.mock('vue-router', async (importOriginal) => {
  const actual = await importOriginal<typeof import('vue-router')>()
  const { reactive } = await import('vue')
  routerHarness.route = reactive({
    name: 'artifact',
    params: {
      organizationId: 'org',
      id: 'orbit',
      collectionId: 'collection',
      artifactId: 'model',
    },
  })
  return {
    ...actual,
    useRoute: () => routerHarness.route,
    useRouter: () => ({ push: routerHarness.push, replace: routerHarness.replace }),
  }
})

vi.mock('@luml/lui', async (importOriginal) => {
  const actual = await importOriginal<typeof import('@luml/lui')>()
  return { ...actual, useToast: () => ({ add: addToast }) }
})

vi.mock('@/stores/orbits', () => ({
  useOrbitsStore: () => ({ getCurrentOrbitPermissions: null }),
}))

vi.mock('@/stores/collections', () => ({
  useCollectionsStore: () => ({ currentCollection: null }),
}))

vi.mock('@/stores/datasets', () => ({
  useDatasetsStore: () => ({ reset: datasetsReset }),
}))

vi.mock('@/components/orbits/tabs/registry/collection/artifact/ArtifactTabs.vue', async () => {
  const { defineComponent } = await import('vue')
  return {
    default: defineComponent({
      name: 'ArtifactTabs',
      props: {
        showModelAttachments: Boolean,
        showDataTab: Boolean,
        showCard: Boolean,
        showExperimentSnapshot: Boolean,
        cardDisabled: Boolean,
        experimentSnapshotDisabled: Boolean,
        modelAttachmentsDisabled: Boolean,
        showFiles: Boolean,
      },
      template: '<div />',
    }),
  }
})

vi.mock('@/components/deployments/create/DeploymentsCreateModal.vue', () => ({
  default: { template: '<div />' },
}))

vi.mock('@/components/orbits/tabs/registry/collection/artifact/ArtifactEditor.vue', () => ({
  default: { template: '<div />' },
}))

vi.mock('@/components/tracks/LinkArtifactToTrack.vue', () => ({
  default: { template: '<div />' },
}))

vi.mock(
  '@/components/orbits/tabs/registry/collection/artifacts-table/ArtifactsDeploymentsModal.vue',
  () => ({ default: { template: '<div />' } }),
)

const mockedAxios = vi.mocked(axios)

function model(): Artifact {
  return {
    id: 'model',
    type: ArtifactTypeEnum.model,
    status: ArtifactStatusEnum.uploaded,
    size: 200,
    file_index: {
      'attachments.tar': [0, 100],
      'attachments.index.json': [100, 50],
    },
    manifest: { producer_tags: [], dynamic_attributes: [], env_vars: [] },
  } as unknown as Artifact
}

function mountPage() {
  const pinia = createPinia()
  setActivePinia(pinia)
  return shallowMount(ArtifactPage, {
    global: {
      plugins: [pinia],
      stubs: {
        RouterView: true,
        DeploymentsCreateModal: true,
        ArtifactEditor: true,
        LinkArtifactToTrack: true,
        ArtifactsDeploymentsModal: true,
      },
      directives: { tooltip: () => {} },
    },
  })
}

function tabsProps(wrapper: ReturnType<typeof mountPage>) {
  const tabs = wrapper.findComponent({ name: 'ArtifactTabs' })
  return {
    showModelAttachments: tabs.props('showModelAttachments'),
    modelAttachmentsDisabled: tabs.props('modelAttachmentsDisabled'),
  }
}

/** The 50-byte attachment index range as the storage returns it: JSON padded with spaces. */
function indexBody(index: Record<string, [number, number]>) {
  return { data: new TextEncoder().encode(JSON.stringify(index).padEnd(50, ' ')).buffer }
}

describe('artifact page', () => {
  it.each([true, false])(
    'uses the weights flag to enable the snapshot tab without an experiment (%s)',
    async (has_weights_summary) => {
      apiMocks.getArtifact.mockResolvedValue({ ...model(), file_index: {}, has_weights_summary })
      const wrapper = mountPage()
      await flushPromises()
      expect(
        wrapper.findComponent({ name: 'ArtifactTabs' }).props('experimentSnapshotDisabled'),
      ).toBe(!has_weights_summary)
    },
  )

  it('shows an error toast when downloading an artifact returns a non-OK response', async () => {
    apiMocks.getArtifact.mockResolvedValue({
      ...model(),
      type: ArtifactTypeEnum.dataset,
      file_index: {},
    })
    vi.stubGlobal('fetch', vi.fn().mockResolvedValue({ ok: false, status: 403 }))
    const wrapper = mountPage()
    await flushPromises()
    const download = wrapper.findAllComponents(LuiButton).at(-1)
    assert.isDefined(download)
    download.vm.$emit('click')
    await flushPromises()

    expect(addToast).toHaveBeenCalledWith(
      expect.objectContaining({ severity: 'error', detail: 'Failed to download artifact' }),
    )
  })

  beforeEach(() => {
    setActivePinia(createPinia())
    apiMocks.getArtifact.mockReset()
    apiMocks.getDownloadUrl.mockReset()
    mockedAxios.get.mockReset()
    datasetsReset.mockReset()
    vi.stubGlobal(
      'URL',
      class extends URL {
        static revokeObjectURL = vi.fn()
      },
    )
    routerHarness.replace.mockReset()
    routerHarness.push.mockReset()
    if (!routerHarness.route) throw new Error('Route harness was not initialized')
    routerHarness.route.name = 'artifact'
    routerHarness.route.params.artifactId = 'model'
    apiMocks.getArtifact.mockResolvedValue(model())
    apiMocks.getDownloadUrl.mockResolvedValue({ url: 'https://download.test/model' })
  })

  afterEach(() => {
    vi.unstubAllGlobals()
  })

  it('shows only Overview, Files and Lineage for a skill artifact, with no Deploy', async () => {
    apiMocks.getArtifact.mockResolvedValue({
      ...model(),
      type: ArtifactTypeEnum.skill,
      file_index: { 'manifest.json': [0, 300], 'skill/SKILL.md': [512, 120] },
    })
    const wrapper = mountPage()

    await flushPromises()

    const tabs = wrapper.findComponent({ name: 'ArtifactTabs' })
    expect(tabs.props()).toMatchObject({
      showFiles: true,
      showCard: false,
      showDataTab: false,
      showExperimentSnapshot: false,
      showModelAttachments: false,
    })
    expect(wrapper.html()).not.toContain('Deploy')
    expect(mockedAxios.get).not.toHaveBeenCalled()
  })

  it('shows no Files tab for a model artifact', async () => {
    mockedAxios.get.mockResolvedValue(indexBody({}))
    const wrapper = mountPage()

    await flushPromises()

    expect(wrapper.findComponent({ name: 'ArtifactTabs' }).props('showFiles')).toBe(false)
  })

  it('enables the tab after reading a non-empty attachment index', async () => {
    mockedAxios.get.mockResolvedValue(indexBody({ 'attachments/report.pdf': [0, 42] }))
    const wrapper = mountPage()

    await flushPromises()

    expect(tabsProps(wrapper)).toEqual({
      showModelAttachments: true,
      modelAttachmentsDisabled: false,
    })
  })

  it('keeps the tab disabled after reading an empty attachment index', async () => {
    mockedAxios.get.mockResolvedValue(indexBody({}))
    const wrapper = mountPage()

    await flushPromises()

    expect(tabsProps(wrapper)).toEqual({
      showModelAttachments: true,
      modelAttachmentsDisabled: true,
    })
  })

  it('shows the tab disabled before attachment availability is known', async () => {
    apiMocks.getDownloadUrl.mockImplementation(() => new Promise(() => {}))
    const wrapper = mountPage()

    await flushPromises()

    expect(tabsProps(wrapper)).toEqual({
      showModelAttachments: true,
      modelAttachmentsDisabled: true,
    })
  })

  it('keeps the tab enabled when index inspection fails', async () => {
    apiMocks.getDownloadUrl.mockRejectedValue(new Error('temporary failure'))
    const wrapper = mountPage()

    await flushPromises()

    expect(tabsProps(wrapper)).toEqual({
      showModelAttachments: true,
      modelAttachmentsDisabled: false,
    })
  })

  it('keeps the tab in place while a retry is running', async () => {
    apiMocks.getDownloadUrl.mockRejectedValueOnce(new Error('temporary failure'))
    const wrapper = mountPage()
    await flushPromises()

    apiMocks.getDownloadUrl.mockImplementation(() => new Promise(() => {}))
    const store = useArtifactsStore()
    assert.isNotNull(store.currentArtifact)
    void store.loadCurrentArtifactAttachments(store.currentArtifact)
    await flushPromises()

    expect(tabsProps(wrapper)).toEqual({
      showModelAttachments: true,
      modelAttachmentsDisabled: true,
    })
  })

  it('stays on a direct attachments route when the attachment index is empty', async () => {
    if (!routerHarness.route) throw new Error('Route harness was not initialized')
    routerHarness.route.name = 'attachments'
    mockedAxios.get.mockResolvedValue({ data: {} })
    mountPage()

    await flushPromises()

    expect(routerHarness.replace).not.toHaveBeenCalled()
  })

  it.each(['success', 'failure'])(
    'clears artifact state before a %s navigation completes',
    async (result) => {
      mockedAxios.get.mockResolvedValue({ data: {} })
      const wrapper = mountPage()
      await flushPromises()
      const store = useArtifactsStore()
      const releaseProvider = vi.fn()
      store.setCurrentModelTag(FNNX_PRODUCER_TAGS_MANIFEST_ENUM.tabular_classification_v1)
      store.setCurrentModelMetadata({} as Parameters<typeof store.setCurrentModelMetadata>[0])
      store.setCurrentModelHtmlBlobUrl('blob:model-a')
      store.setExperimentSnapshotProvider({} as ExperimentSnapshotProvider, releaseProvider)
      const resetsBeforeNavigation = datasetsReset.mock.calls.length
      let resolveArtifact!: (artifact: Artifact) => void
      let rejectArtifact!: (error: Error) => void
      apiMocks.getArtifact.mockReturnValueOnce(
        new Promise<Artifact>((resolve, reject) => {
          resolveArtifact = resolve
          rejectArtifact = reject
        }),
      )

      if (!routerHarness.route) throw new Error('Route harness was not initialized')
      routerHarness.route.params.artifactId = 'model-b'
      await flushPromises()

      expect(store.currentArtifact).toBeNull()
      expect(store.currentModelTag).toBeNull()
      expect(store.currentModelMetadata).toBeNull()
      expect(store.currentModelHtmlBlobUrl).toBeNull()
      expect(store.experimentSnapshotProvider).toBeNull()
      expect(releaseProvider).toHaveBeenCalledOnce()
      expect(datasetsReset).toHaveBeenCalledTimes(resetsBeforeNavigation + 1)
      expect(URL.revokeObjectURL).toHaveBeenCalledExactlyOnceWith('blob:model-a')
      expect(store.attachmentsIndex).toBeNull()
      expect(store.attachmentsStatus).toBe('idle')

      if (result === 'success') resolveArtifact({ ...model(), id: 'model-b' })
      else rejectArtifact(new Error('not found'))
      await flushPromises()

      expect(store.currentArtifact?.id ?? null).toBe(result === 'success' ? 'model-b' : null)
      expect(store.currentModelMetadata).toBeNull()
      expect(store.experimentSnapshotProvider).toBeNull()
      wrapper.unmount()
      expect(releaseProvider).toHaveBeenCalledOnce()
      expect(URL.revokeObjectURL).toHaveBeenCalledExactlyOnceWith('blob:model-a')
    },
  )

  it('retains cached card and snapshot state across tabs and clears it on teardown', async () => {
    mockedAxios.get.mockResolvedValue({ data: {} })
    const wrapper = mountPage()
    await flushPromises()
    const store = useArtifactsStore()
    const metadata = {
      metrics: {
        performance: { train: { ACC: 1, PRECISION: 1, RECALL: 1, F1: 1, SC_SCORE: 1 } },
        permutation_feature_importance_train: { importances: [] },
      },
    }
    const provider = {} as ExperimentSnapshotProvider
    const releaseProvider = vi.fn()
    store.setCurrentModelTag(FNNX_PRODUCER_TAGS_MANIFEST_ENUM.tabular_classification_v1)
    store.setCurrentModelMetadata(metadata)
    store.setCurrentModelHtmlBlobUrl('blob:card')
    store.setExperimentSnapshotProvider(provider, releaseProvider)

    if (!routerHarness.route) throw new Error('Route harness was not initialized')
    for (const tab of ['artifact-card', 'artifact', 'experiment-snapshot']) {
      routerHarness.route.name = tab
      await flushPromises()
      expect(store.currentModelMetadata).toEqual(metadata)
      expect(store.currentModelHtmlBlobUrl).toBe('blob:card')
      expect(store.experimentSnapshotProvider).toEqual(provider)
      expect(releaseProvider).not.toHaveBeenCalled()
    }
    expect(apiMocks.getArtifact).toHaveBeenCalledTimes(1)
    expect(URL.revokeObjectURL).not.toHaveBeenCalled()
    const resetsBeforeUnmount = datasetsReset.mock.calls.length

    wrapper.unmount()

    expect(store.currentArtifact).toBeNull()
    expect(store.currentModelTag).toBeNull()
    expect(store.currentModelMetadata).toBeNull()
    expect(store.currentModelHtmlBlobUrl).toBeNull()
    expect(store.experimentSnapshotProvider).toBeNull()
    expect(releaseProvider).toHaveBeenCalledTimes(1)
    expect(URL.revokeObjectURL).toHaveBeenCalledExactlyOnceWith('blob:card')
    expect(datasetsReset).toHaveBeenCalledTimes(resetsBeforeUnmount + 1)
  })
})
