import { mount } from '@vue/test-utils'
import { reactive } from 'vue'
import { describe, expect, it, vi } from 'vitest'
import OrganizationManagePopover from './OrganizationManagePopover.vue'

const organizationStore = reactive<{
  currentOrganization: { id: string; name: string; permissions: object; members_count?: number }
  availableOrganizations: { id: string; name: string }[]
}>({
  currentOrganization: { id: 'org', name: 'Organization', permissions: {} },
  availableOrganizations: [{ id: 'org', name: 'Organization' }],
})
vi.mock('@/stores/organization', () => ({ useOrganizationStore: () => organizationStore }))
vi.mock('@/stores/orbits', () => ({ useOrbitsStore: () => ({ orbitsList: [] }) }))
vi.mock('primevue', async (importOriginal) => ({
  ...(await importOriginal<typeof import('primevue')>()),
  useToast: () => ({ add: vi.fn() }),
}))
vi.mock('vue-router', () => ({
  useRoute: () => ({ params: {}, matched: [], name: 'home' }),
  useRouter: () => ({ push: vi.fn() }),
}))

function members(count: number | undefined) {
  organizationStore.currentOrganization = {
    id: 'org',
    name: 'Organization',
    permissions: {},
    members_count: count,
  }
  const wrapper = mount(OrganizationManagePopover, {
    global: {
      stubs: {
        'd-button': true,
        UiId: true,
        OrganizationLeavePopover: true,
        OrganizationCreator: true,
        Avatar: true,
        Dialog: true,
        Popover: { template: '<div><slot /></div>' },
      },
    },
  })
  const line = wrapper.find('.members')
  return line.exists() ? line.text() : null
}

describe('OrganizationManagePopover', () => {
  it('counts the members of the current organization', () => {
    expect(members(1)).toBe('1 member')
    expect(members(3)).toBe('3 members')
  })

  it('leaves the line out while the count is unknown', () => {
    expect(members(undefined)).toBeNull()
  })
})
