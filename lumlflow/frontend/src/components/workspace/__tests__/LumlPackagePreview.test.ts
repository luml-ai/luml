import { flushPromises, mount } from '@vue/test-utils'
import { afterEach, expect, it, vi } from 'vitest'
import LumlPackagePreview from '../LumlPackagePreview.vue'

const inspectFile = vi.hoisted(() => vi.fn())
vi.mock('@/api/slices/workspace/workspace.api', () => ({ workspaceApi: { inspectFile } }))
vi.mock('@/components/upload/UploadButton.vue', () => ({ default: { template: '<div />' } }))
vi.mock('@/components/ui/code-editor/UiCodeEditor.vue', () => ({
  default: { template: '<pre />' },
}))
vi.mock('@luml/attachments', () => ({ FilePreview: { template: '<div />' } }))

afterEach(() => {
  vi.restoreAllMocks()
})

it('shows weights before the manifest only for models carrying a summary', async () => {
  vi.spyOn(HTMLElement.prototype, 'clientHeight', 'get').mockReturnValue(320)
  vi.spyOn(HTMLElement.prototype, 'clientWidth', 'get').mockReturnValue(640)
  vi.spyOn(HTMLCanvasElement.prototype, 'getContext').mockReturnValue(null)
  const model = { kind: 'model', manifest: {}, files: [] }
  const layer = {
    name: 'weight',
    shape: [1],
    parameters: 1,
    min: 2,
    max: 2,
    mean: 2,
    std: 0,
    counts: [1],
  }
  const graph = { nodes: [{ id: 'input', type: 'input' }], edges: [] }
  inspectFile
    .mockResolvedValueOnce({ ...model, model_graph: graph, weights_summary: { layers: [layer] } })
    .mockResolvedValueOnce(model)
  const wrapper = mount(LumlPackagePreview, {
    props: {
      file: {
        path: '/work/model.luml',
        name: 'model.luml',
        modified_at: '2026-01-01T00:00:00Z',
        is_symlink: false,
        size: 1024,
      },
      refreshKey: 0,
    },
  })
  await flushPromises()
  expect(wrapper.findAll('h3').map((h) => h.text())).toEqual(['Weights', 'Manifest', 'Contents'])
  expect(wrapper.get('tbody').text()).toContain('weight')
  expect(wrapper.getComponent({ name: 'ModelWeights' }).props('graph')).toEqual(graph)
  await wrapper.setProps({ refreshKey: 1 })
  await flushPromises()
  expect(wrapper.findAll('h3').map((h) => h.text())).toEqual(['Manifest', 'Contents'])
  wrapper.unmount()
})
