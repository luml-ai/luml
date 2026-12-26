import { mount, flushPromises, RouterLinkStub } from '@vue/test-utils'
import { expect, it, vi } from 'vitest'
import RerunParent from '../RerunParent.vue'

const { getGraph, getExperimentInput } = vi.hoisted(() => ({
  getGraph: vi.fn(),
  getExperimentInput: vi.fn(),
}))
vi.mock('@/lib/api', () => ({ api: { lineage: { getGraph, getExperimentInput } } }))
vi.mock('vue-router', () => ({
  useRoute: () => ({ params: { organizationId: 'org', id: 'orbit', artifactId: 'C' } }),
}))

async function renderParent(experiment_id: string, deleted: boolean, truncated = false) {
  getGraph.mockResolvedValue({
    truncated,
    nodes: [
      { id: 'c', artifact_id: 'C' },
      { id: 'a', artifact_id: 'A', experiment_id: 'parent', data: { collection_id: 'wrong' } },
      {
        id: 'b',
        artifact_id: deleted ? null : 'B',
        experiment_id,
        is_deleted: deleted,
        data: deleted ? null : { collection_id: 'models' },
      },
      { id: 'other', is_deleted: true, experiment_id: 'other' },
    ],
    edges: [
      { source: 'b', target: 'c' },
      { source: 'c', target: 'a' },
      { source: 'other', target: 'c' },
    ],
  })
  const wrapper = mount(RerunParent, {
    props: { id: 'parent', name: 'tts-ft-v2' },
    global: { stubs: { RouterLink: RouterLinkStub } },
  })
  await flushPromises()
  return wrapper
}

it('opens the direct input carrying the parent experiment, even inside a model', async () => {
  const view = await renderParent('parent', false)
  expect(getGraph).toHaveBeenCalledWith('org', 'orbit', 'C', 1)
  expect(view.findComponent(RouterLinkStub).props('to')).toEqual({
    name: 'experiment-snapshot',
    params: { organizationId: 'org', id: 'orbit', collectionId: 'models', artifactId: 'B' },
  })
  expect(view.text()).toBe('tts-ft-v2')
})
it('marks a deleted parent by its retained experiment id', async () => {
  const view = await renderParent('parent', true)
  expect(view.find('a').exists()).toBe(false)
  expect(view.text()).toBe('tts-ft-v2 (deleted)')
})
it('leaves a never uploaded parent plain despite other deleted inputs', async () => {
  const view = await renderParent('unrelated', true)
  expect(view.find('a').exists()).toBe(false)
  expect(view.text()).toBe('tts-ft-v2')
})

it('links a parent outside the truncated graph and marks it after deletion', async () => {
  getExperimentInput.mockResolvedValueOnce({
    artifact_id: 'late-parent',
    experiment_id: 'parent',
    data: { collection_id: 'experiments' },
  })
  const live = await renderParent('unrelated', false, true)
  expect(getExperimentInput).toHaveBeenCalledWith('org', 'orbit', 'C', 'parent')
  expect(live.getComponent(RouterLinkStub).props('to').params).toMatchObject({
    collectionId: 'experiments',
    artifactId: 'late-parent',
  })
  getExperimentInput.mockResolvedValueOnce({ experiment_id: 'parent', is_deleted: true })
  const deleted = await renderParent('unrelated', false, true)
  expect(deleted.find('a').exists()).toBe(false)
  expect(deleted.text()).toBe('tts-ft-v2 (deleted)')
})
