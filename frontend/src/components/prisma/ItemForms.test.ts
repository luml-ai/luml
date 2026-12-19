import { LuiSelect } from '@luml/lui'
import { flushPromises, mount } from '@vue/test-utils'
import { expect, it, vi } from 'vitest'
import TaskForm from './TaskForm.vue'
import WorkflowForm from './WorkflowForm.vue'

const listBranches = vi.hoisted(() => vi.fn().mockResolvedValue(['main', 'prisma/task']))
vi.mock('@/stores/auth', () => ({ useAuthStore: () => ({ isAuth: true }) }))
vi.mock('@/stores/organization', () => ({
  useOrganizationStore: () => ({ currentOrganization: { id: 'org' } }),
}))
vi.mock('@/lib/api', () => ({
  api: {
    dataAgent: {
      listBranches,
      listAvailableAgents: async () => [{ id: 'agent', name: 'Agent' }],
    },
    getOrganizationOrbits: async () => [{ id: 'orbit', name: 'Orbit' }],
    orbitCollections: {
      getCollectionsList: async () => ({ items: [{ id: 'collection', name: 'Collection' }] }),
    },
  },
}))

const props = { loading: false, repositories: [{ id: 'repo', name: 'Repo', path: '/repo' }] }

it('uses the selected repository path to load branches and accepts a custom base branch', async () => {
  const wrapper = mount(TaskForm, { props })
  await flushPromises()
  wrapper.vm.submit()
  expect(wrapper.emitted('submit')).toBeUndefined()
  const [repo, branch] = wrapper.findAllComponents(LuiSelect)
  repo.vm.$emit('update:modelValue', 'repo')
  await flushPromises()
  expect(listBranches).toHaveBeenCalledWith('/repo', { signal: expect.any(AbortSignal) })
  expect(branch.props('options')).toEqual([{ value: 'main', label: 'main' }])
  await wrapper.get('#showAgentBranchesTask').trigger('click')
  expect(branch.props('options')).toHaveLength(2)
  await branch.get('input').setValue('custom')
  wrapper.vm.submit()
  expect(wrapper.emitted('submit')).toEqual([
    [expect.objectContaining({ repository_id: 'repo', agent_id: 'agent', base_branch: 'custom' })],
  ])
  wrapper.unmount()
})

it('resets the workflow collection when the orbit is cleared', async () => {
  const wrapper = mount(WorkflowForm, { props })
  await flushPromises()
  wrapper.getComponent(LuiSelect).vm.$emit('update:modelValue', 'repo')
  await wrapper.get('#uploadEnabled').trigger('click')
  await flushPromises()
  const orbit = wrapper.findAllComponents(LuiSelect)[3]
  orbit.vm.$emit('update:modelValue', 'orbit')
  await flushPromises()
  const collection = wrapper.findAllComponents(LuiSelect)[4]
  expect(collection.props('options')).toEqual([{ value: 'collection', label: 'Collection' }])
  collection.vm.$emit('update:modelValue', 'collection')
  await orbit.get('[aria-label="Clear selection"]').trigger('click')
  await flushPromises()
  expect(wrapper.findAllComponents(LuiSelect)).toHaveLength(4)
  wrapper.vm.submit()
  expect(wrapper.emitted('submit')).toEqual([
    [
      expect.objectContaining({
        repository_id: 'repo',
        agent_id: 'agent',
        luml_collection_id: undefined,
        luml_orbit_id: undefined,
        luml_organization_id: undefined,
      }),
    ],
  ])
  wrapper.unmount()
})
