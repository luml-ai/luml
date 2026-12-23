import { Blob } from 'node:buffer'
import JSZip from 'jszip'
import { createPinia, setActivePinia } from 'pinia'
import { enableAutoUnmount, flushPromises, shallowMount } from '@vue/test-utils'
import { afterEach, beforeEach, describe, expect, it, vi } from 'vitest'
import { nextTick } from 'vue'
import CardView from '../CardView.vue'
import UiZoom from '@/components/ui/UiZoom.vue'
import { useArtifactsStore } from '@/stores/artifacts'
import { useThemeStore } from '@/stores/theme'
import { ModelDownloader } from '@/lib/bucket-service'
import {
  FNNX_PRODUCER_TAGS_MANIFEST_ENUM as Tags,
  FNNX_PRODUCER_TAGS_METADATA_ENUM as Metadata,
} from '@/lib/fnnx/FnnxService'
import type { ModelArtifact } from '@/lib/api/artifacts/interfaces'

enableAutoUnmount(afterEach)

const SIGNED_URL = 'https://bucket.test/o/card.zip?X-Amz-Signature=secret-4817&X-Amz-Credential=k'
const CARD = 'meta_artifacts/dataforce.studio~c~~c~model_card~c~v1~~et~~abc/model_card.zip'

function artifact(tag: Tags, card = false): ModelArtifact {
  return {
    id: 'model',
    manifest: { producer_tags: [tag] },
    file_index: { 'meta.json': [0, 10], ...(card && { [CARD]: [10, 100] }) },
  } as unknown as ModelArtifact
}

describe('CardView', () => {
  beforeEach(() => {
    setActivePinia(createPinia())
    vi.stubGlobal('matchMedia', () => ({ matches: false, addEventListener: vi.fn() }))
  })
  afterEach(() => {
    vi.restoreAllMocks()
    vi.unstubAllGlobals()
    localStorage.clear()
  })

  it.each([
    Tags.tabular_classification_v1,
    Tags.tabular_regression_v1,
    Tags.forecasting_v1,
    Tags.prompt_optimization_v1,
  ])(
    'opens the embedded card before %s metadata and switches theme without a reload',
    async (tag) => {
      const store = useArtifactsStore()
      store.currentArtifact = artifact(tag, true)
      if (tag === Tags.tabular_classification_v1) {
        store.setCurrentModelTag(tag)
        store.setCurrentModelMetadata({
          metrics: {
            performance: { train: { ACC: 1, PRECISION: 1, RECALL: 1, F1: 1, SC_SCORE: 1 } },
            permutation_feature_importance_train: { importances: [] },
          },
        })
      }
      const theme = useThemeStore()
      theme.changeTheme()
      const zip = new JSZip()
        .file('other.txt', 'Skipped')
        .file('index.html', '<html data-luml-theme="auto"><head></head></html>')
      const download = vi
        .spyOn(ModelDownloader.prototype, 'getFileFromBucket')
        .mockResolvedValue(await zip.generateAsync({ type: 'arraybuffer' }))
      const createObjectURL = vi.fn<(blob: Blob) => string>().mockReturnValue('blob:card')
      vi.stubGlobal('Blob', Blob)
      vi.stubGlobal('URL', { createObjectURL })

      const view = shallowMount(CardView, {
        global: { stubs: { CollectionModelCardHtml: false } },
      })
      await vi.waitFor(() => expect(view.find('iframe').exists()).toBe(true))
      expect(download).toHaveBeenCalledExactlyOnceWith(store.currentArtifact.file_index, CARD, true)
      const html = await createObjectURL.mock.calls[0]?.[0].text()
      expect(html).toContain('data-luml-theme="dark"')
      const frame = view.get('iframe')
      expect(frame.attributes('sandbox')).toBe('allow-scripts')
      const postMessage = vi.fn()
      Object.defineProperty(frame.element, 'contentWindow', { value: { postMessage } })
      await frame.trigger('load')
      expect(postMessage).toHaveBeenCalledWith({ type: 'luml:theme', theme: 'dark' }, '*')

      theme.changeTheme()
      await nextTick()
      expect(postMessage).toHaveBeenLastCalledWith({ type: 'luml:theme', theme: 'light' }, '*')
      expect(view.get('iframe').element).toBe(frame.element)
      expect(frame.attributes('src')).toBe('blob:card')
      expect(createObjectURL).toHaveBeenCalledOnce()
    },
  )

  it('adds controls to earlier Express graphs and hides outer zoom only for the active frame', async () => {
    const store = useArtifactsStore()
    store.currentArtifact = artifact(Tags.prompt_optimization_v1, true)
    const legacy =
      '<title>Prompt optimization</title></head><body><div class="graph" style="width:640px"></div></body>'
    const zip = new JSZip().file('index.html', '<html><head>' + legacy + '</html>')
    vi.spyOn(ModelDownloader.prototype, 'getFileFromBucket').mockResolvedValue(
      await zip.generateAsync({ type: 'arraybuffer' }),
    )
    const createObjectURL = vi.fn<(blob: Blob) => string>().mockReturnValue('blob:graph')
    vi.stubGlobal('Blob', Blob)
    vi.stubGlobal('URL', { createObjectURL })
    const view = shallowMount(CardView, {
      global: { stubs: { CollectionModelCardHtml: false } },
    })
    await vi.waitFor(() => expect(view.find('iframe').exists()).toBe(true))
    const html = await createObjectURL.mock.calls[0]?.[0].text()
    expect(html).toContain('id="graph-tools"')
    const frame = view.get('iframe')
    const source = window.document.createElement('iframe')
    document.body.appendChild(source)
    try {
      Object.defineProperty(frame.element, 'contentWindow', { value: source.contentWindow })
      const data = { type: 'luml:graph-ready' }
      window.dispatchEvent(new MessageEvent('message', { source: window, data }))
      await nextTick()
      expect(view.findComponent(UiZoom).exists()).toBe(true)
      window.dispatchEvent(new MessageEvent('message', { source: source.contentWindow, data }))
      await nextTick()
      expect(view.findComponent(UiZoom).exists()).toBe(false)
      store.setCurrentModelHtmlBlobUrl('blob:other')
      await nextTick()
      expect(view.findComponent(UiZoom).exists()).toBe(true)
    } finally {
      source.remove()
    }
  })

  it.each([
    [
      Tags.tabular_regression_v1,
      Metadata.contains_regression_metrics_v1,
      'CollectionModelCardTabular',
    ],
    [
      Tags.forecasting_v1,
      Metadata.contains_forecasting_metrics_v1,
      'CollectionModelCardForecasting',
    ],
    [
      Tags.prompt_optimization_v1,
      Metadata.contains_prompt_fusion_v1,
      'CollectionModelCardPromptOptimization',
    ],
  ] as const)('uses the %s component when there is no native card', async (tag, metadata, name) => {
    useArtifactsStore().currentArtifact = artifact(tag)
    const payload =
      tag === Tags.forecasting_v1 ? { metrics: {}, model_config: {} } : { metrics: {}, edges: [] }
    vi.spyOn(ModelDownloader.prototype, 'getFileFromBucket').mockResolvedValue([
      { producer_tags: [metadata], payload },
    ])
    const view = shallowMount(CardView)
    await flushPromises()
    expect(view.findComponent({ name }).exists()).toBe(true)
  })

  it('logs a failed card download without the signed URL', async () => {
    // An axios error keeps the request, URL included, in its config.
    vi.spyOn(ModelDownloader.prototype, 'getFileFromBucket').mockRejectedValue(
      Object.assign(new Error(`Request failed with status code 403 for ${SIGNED_URL}`), {
        config: { url: SIGNED_URL },
        response: { status: 403 },
      }),
    )
    const logged: unknown[][] = []
    vi.spyOn(console, 'error').mockImplementation((...args: unknown[]) => logged.push(args))
    const store = useArtifactsStore()
    store.currentArtifact = {
      id: 'model',
      manifest: { producer_tags: [] },
      file_index: { 'card.zip': [0, 10] },
    } as unknown as ModelArtifact

    shallowMount(CardView)
    await flushPromises()

    expect(logged).toHaveLength(1)
    const text = logged.flat().map((value) => (typeof value === 'string' ? value : 'object'))
    expect(text).toEqual([
      'Model card could not be loaded: Request failed with status code 403 for https://bucket.test',
    ])
  })
})
