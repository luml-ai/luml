import { flushPromises, mount } from '@vue/test-utils'
import { expect, it, vi } from 'vitest'
import SnapshotView from '../SnapshotView.vue'

const harness = vi.hoisted(() => ({
  artifact: {
    id: 'm',
    type: 'model',
    size: 100,
    has_weights_summary: true,
    file_index: {} as Record<string, [number, number]>,
  },
  init: vi.fn(),
  getFile: vi.fn(),
}))
vi.mock('@/stores/artifacts', () => ({
  useArtifactsStore: () => ({
    currentArtifact: harness.artifact,
    downloadUrlSource: vi.fn(),
    experimentSnapshotProvider: null,
  }),
}))
vi.mock('@/lib/bucket-service', () => ({
  ModelDownloader: class {
    getFileFromBucket = harness.getFile
  },
}))
vi.mock('@/hooks/useExperimentSnapshotsDatabaseProvider', () => ({
  useExperimentSnapshotsDatabaseProvider: () => ({ init: harness.init }),
}))
vi.mock('@/helpers/helpers', () => ({ getArtifactColorByIndex: vi.fn() }))
vi.mock('@/stores/theme', () => ({ useThemeStore: () => ({}) }))
vi.mock('../RerunParent.vue', () => ({ default: { template: '<span />' } }))
vi.mock('@luml/experiments', () => ({
  ModelWeights: {
    props: ['summary', 'graph'],
    template: '<div>{{summary.layers[0].name}} {{graph?.nodes[0].id}}</div>',
  },
  ExperimentSnapshot: { template: '<div>Experiment</div>' },
}))

it.each([true, false])(
  'opens the weights independently of snapshot presence (%s)',
  async (snapshot) => {
    harness.artifact.file_index = {
      'meta.json': [0, 20],
      'meta_artifacts/opaque/weights_summary.json': [20, 20],
      'meta_artifacts/trace/model_graph.json': [40, 10],
    }
    if (snapshot) harness.artifact.file_index['exp.db'] = [50, 50]
    harness.init.mockResolvedValue(undefined)
    harness.getFile
      .mockResolvedValueOnce([
        { id: 'opaque', producer_tags: ['luml.ai::weights_summary:v1'] },
        { id: 'trace', producer_tags: ['luml.ai::model_graph:v1'] },
      ])
      .mockResolvedValueOnce({
        layers: [
          {
            name: 'decoder.weight',
            parameters: 1,
            shape: [1],
            mean: 2,
            std: 0,
            min: 2,
            max: 2,
            counts: [1],
          },
        ],
      })
      .mockResolvedValueOnce({ nodes: [{ id: 'text', type: 'input' }], edges: [] })
    const wrapper = mount(SnapshotView, { global: { stubs: { Skeleton: true } } })
    await flushPromises()
    expect(wrapper.text()).toContain('decoder.weight')
    expect(wrapper.text()).toContain('text')
    expect(harness.init).toHaveBeenCalledTimes(snapshot ? 1 : 0)
    wrapper.unmount()
  },
)
