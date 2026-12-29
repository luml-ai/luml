import { mount } from '@vue/test-utils'
import { reactive } from 'vue'
import { afterEach, expect, it, vi } from 'vitest'
import OrbitCreator from './OrbitCreator.vue'

const stores = vi.hoisted(() => ({ orbits: { orbitsList: [] as { id: string; name: string }[] } }))
vi.mock('@/stores/orbits', () => ({ useOrbitsStore: () => reactive(stores.orbits) }))
vi.mock('@/stores/organization', () => ({ useOrganizationStore: () => ({}) }))
vi.mock('@/stores/buckets', () => ({ useBucketsStore: () => ({ buckets: [] }) }))
vi.mock('@/stores/relays', () => ({ useRelaysStore: () => ({ relays: [] }) }))
vi.mock('@/lib/api', () => ({ api: { agents: { list: async () => [] } } }))
vi.mock('@/stores/user', () => ({ useUserStore: () => ({}) }))
vi.mock('@luml/lui', async (original) => ({
  ...(await original<typeof import('@luml/lui')>()),
  useToast: () => ({ add: vi.fn() }),
}))
afterEach(() => {
  vi.useRealTimers()
})

it('validates names against orbit lists loaded after the creator mounts', async () => {
  vi.useFakeTimers({ toFake: ['setTimeout', 'clearTimeout'] })
  const wrapper = mount(OrbitCreator, {
    props: { organizationId: 'org', visible: true },
    global: { stubs: { LuiDialog: { template: '<div><slot /></div>' }, RouterLink: true } },
  })
  const name = wrapper.get('#name')
  await name.setValue('Existing Orbit')
  await wrapper.get('form').trigger('submit')
  await vi.runAllTimersAsync()
  expect(name.attributes('aria-invalid')).toBe('false')
  reactive(stores.orbits).orbitsList = [{ id: 'o1', name: 'Existing Orbit' }]
  await wrapper.get('form').trigger('submit')
  await vi.runAllTimersAsync()
  expect(name.attributes('aria-invalid')).toBe('true')
  expect(wrapper.text()).toContain('An Orbit with this name already exists')
  wrapper.unmount()
})
