import { flushPromises, shallowMount } from '@vue/test-utils'
import { createPinia, setActivePinia } from 'pinia'
import { afterEach, beforeEach, describe, expect, it, vi } from 'vitest'
import { api } from '@/lib/api'
import type { Orbit, Organization } from '@/lib/api/api.interfaces'
import { useOrbitsStore } from '@/stores/orbits'
import { useOrganizationStore } from '@/stores/organization'
import { LocalStorageService } from '@/utils/services/LocalStorageService'
import OrganizationDelete from '@/components/organizations/OrganizationDelete.vue'
import OrganizationLimits from '@/components/organizations/OrganizationLimits.vue'
import UiCircleProgress from '@/components/ui/UiCircleProgress.vue'
import OrganizationPage from '../index.vue'

const harness = vi.hoisted(() => ({
  route: { name: 'organization', params: { id: 'organization-b' } },
  routerPush: vi.fn(),
  routerReplace: vi.fn(),
  toastAdd: vi.fn(),
}))

vi.mock('vue-router', async (importOriginal) => {
  const actual = await importOriginal<typeof import('vue-router')>()
  return {
    ...actual,
    useRoute: () => harness.route,
    useRouter: () => ({ push: harness.routerPush, replace: harness.routerReplace }),
  }
})
vi.mock('@luml/lui', async (importOriginal) => {
  const actual = await importOriginal<typeof import('@luml/lui')>()
  return { ...actual, useToast: () => ({ add: harness.toastAdd }) }
})
vi.mock('@/lib/api', () => ({
  api: {
    getOrganizations: vi.fn(),
    getOrganizationOrbits: vi.fn(),
    getOrganization: vi.fn(),
    getOrbitDetails: vi.fn(),
  },
}))

const organizationA = { id: 'organization-a', name: 'A', role: 'owner' } as Organization
const organizationB = { id: 'organization-b', name: 'B', role: 'owner' } as Organization
const orbitsByOrganization: Record<string, Orbit[]> = {
  'organization-a': [{ id: 'orbit-a', name: 'Orbit A' } as Orbit],
  'organization-b': [{ id: 'orbit-b', name: 'Orbit B' } as Orbit],
}

function mountPage(renderLimits = false) {
  return shallowMount(OrganizationPage, {
    global: {
      stubs: {
        UiPageLoader: true,
        OrganizationLocked: true,
        OrganizationInfo: true,
        OrganizationLimits: !renderLimits,
        OrganizationTabs: true,
        RouterView: true,
      },
    },
  })
}

describe('OrganizationPage', () => {
  let wrapper: ReturnType<typeof shallowMount> | null = null

  beforeEach(() => {
    setActivePinia(createPinia())
    localStorage.clear()
    vi.resetAllMocks()
    vi.mocked(api.getOrganizationOrbits).mockImplementation(
      async (id: string) => orbitsByOrganization[id],
    )
    vi.mocked(api.getOrganization).mockImplementation(
      async (id: string) =>
        ({ id, orbits: [], members: [], invites: [], usage_limits: [] }) as never,
    )
    vi.mocked(api.getOrbitDetails).mockResolvedValue({} as never)
  })

  afterEach(() => wrapper?.unmount())

  it('renders package rows and updates occupied member slots when an invite is removed', async () => {
    const store = useOrganizationStore()
    const rows = [
      { name: 'members', label: 'users limit per organization', used: 3, limit: 3 },
      { name: 'reports', label: 'reports per month', used: 5, limit: 5 },
      { name: 'disabled', label: 'disabled limit', used: 0, limit: 0 },
    ]
    vi.mocked(api.getOrganization).mockResolvedValue({
      id: organizationB.id,
      members: [{ id: 'one' }, { id: 'two' }],
      invites: [{ id: 'pending' }],
      orbits: [],
      usage_limits: rows,
    } as never)
    vi.mocked(api.getOrganizations).mockResolvedValue([organizationB])
    await store.getAvailableOrganizations()
    wrapper = mountPage(true)
    await flushPromises()
    const card = wrapper.getComponent(OrganizationLimits)
    expect(card.text()).toContain('5/5')
    expect(card.text()).toContain('reports per month')
    expect(card.text()).toContain('3/3')
    expect(card.text()).toContain('1 pending invite')
    expect(card.findAllComponents(UiCircleProgress).map((ring) => ring.props('progress'))).toEqual([
      100, 100, 0,
    ])

    store.removeInviteFromCurrentOrganization('pending')
    await wrapper.vm.$nextTick()
    expect(card.text()).toContain('2/3')
    expect(card.text()).not.toContain('pending invite')
    expect(card.findAllComponents(UiCircleProgress)[0].props('progress')).toBeCloseTo(200 / 3)
  })

  it('shows a package row whose usage is unknown without a number', async () => {
    const store = useOrganizationStore()
    vi.mocked(api.getOrganization).mockResolvedValue({
      id: organizationB.id,
      members: [],
      invites: [],
      orbits: [],
      usage_limits: [{ name: 'reports', label: 'reports per month', used: null, limit: 5 }],
    } as never)
    vi.mocked(api.getOrganizations).mockResolvedValue([organizationB])
    await store.getAvailableOrganizations()
    wrapper = mountPage(true)
    await flushPromises()
    const card = wrapper.getComponent(OrganizationLimits)
    expect(card.text()).toContain('–/5')
    expect(card.getComponent(UiCircleProgress).props('progress')).toBe(0)
  })

  it('loads the URL organization orbits when reloaded before the organization list resolves', async () => {
    LocalStorageService.set('currentOrganizationId', organizationA.id)
    let resolveOrganizations!: (value: Organization[]) => void
    vi.mocked(api.getOrganizations).mockReturnValue(
      new Promise((resolve) => {
        resolveOrganizations = resolve
      }),
    )
    const organizationStore = useOrganizationStore()
    const orbitsStore = useOrbitsStore()
    const organizationsLoaded = organizationStore.getAvailableOrganizations()

    wrapper = mountPage()
    await flushPromises()
    resolveOrganizations([organizationA, organizationB])
    await organizationsLoaded
    await flushPromises()

    expect(organizationStore.currentOrganization?.id).toBe(organizationB.id)
    expect(orbitsStore.orbitsList).toEqual(orbitsByOrganization[organizationB.id])
    expect(orbitsStore.currentOrbitId).toBe('orbit-b')
    expect(api.getOrganizationOrbits).not.toHaveBeenCalledWith(organizationA.id)
    expect(harness.routerPush).not.toHaveBeenCalled()
  })

  it('replaces the previous organization orbits when opening another organization', async () => {
    vi.mocked(api.getOrganizations).mockResolvedValue([organizationA, organizationB])
    const organizationStore = useOrganizationStore()
    const orbitsStore = useOrbitsStore()
    await organizationStore.getAvailableOrganizations()
    expect(orbitsStore.currentOrbitId).toBe('orbit-a')

    wrapper = mountPage()
    await flushPromises()

    expect(organizationStore.currentOrganization?.id).toBe(organizationB.id)
    expect(orbitsStore.orbitsList).toEqual(orbitsByOrganization[organizationB.id])
    expect(orbitsStore.currentOrbitId).toBe('orbit-b')
    expect(harness.routerPush).not.toHaveBeenCalled()
  })

  it('switches after an in-flight organization refresh instead of racing it', async () => {
    vi.mocked(api.getOrganizations).mockResolvedValueOnce([organizationA, organizationB])
    const organizationStore = useOrganizationStore()
    const orbitsStore = useOrbitsStore()
    await organizationStore.getAvailableOrganizations()
    let resolveRefresh!: (value: Organization[]) => void
    vi.mocked(api.getOrganizations).mockReturnValueOnce(
      new Promise((resolve) => {
        resolveRefresh = resolve
      }),
    )
    const refresh = organizationStore.getAvailableOrganizations()

    wrapper = mountPage()
    await flushPromises()
    expect(organizationStore.currentOrganization?.id).toBe(organizationA.id)

    resolveRefresh([organizationA, organizationB])
    await refresh
    await flushPromises()

    expect(organizationStore.currentOrganization?.id).toBe(organizationB.id)
    expect(orbitsStore.orbitsList).toEqual(orbitsByOrganization[organizationB.id])
  })

  it('shows an error when reloading the current organization details fails', async () => {
    harness.route.params.id = organizationA.id
    vi.mocked(api.getOrganizations).mockResolvedValue([organizationA, organizationB])
    const organizationStore = useOrganizationStore()
    await organizationStore.getAvailableOrganizations()
    vi.mocked(api.getOrganization).mockRejectedValueOnce(new Error('unavailable'))

    wrapper = mountPage()
    await flushPromises()

    expect(harness.toastAdd).toHaveBeenCalledWith(
      expect.objectContaining({
        severity: 'error',
        detail: 'Unable to retrieve organization data',
      }),
    )
    expect(organizationStore.loading).toBe(false)
    harness.route.params.id = organizationB.id
  })

  it('redirects home when the URL organization is no longer available', async () => {
    harness.route.params.id = 'organization-deleted'
    vi.mocked(api.getOrganizations).mockResolvedValue([organizationA, organizationB])
    const organizationStore = useOrganizationStore()
    await organizationStore.getAvailableOrganizations()

    wrapper = mountPage()
    await flushPromises()

    expect(harness.routerReplace).toHaveBeenCalledWith({ name: 'home' })
    expect(organizationStore.currentOrganization?.id).toBe(organizationA.id)
    expect(LocalStorageService.get('currentOrganizationId')).toBe(organizationA.id)
    expect(api.getOrganizationOrbits).not.toHaveBeenCalledWith('organization-deleted')
    expect(api.getOrganization).not.toHaveBeenCalledWith('organization-deleted')
    expect(harness.toastAdd).not.toHaveBeenCalled()
    harness.route.params.id = organizationB.id
  })

  it('does not request details or show an error for a member of the current organization', async () => {
    const memberOrganization = { ...organizationA, role: 'member' } as Organization
    harness.route.params.id = memberOrganization.id
    vi.mocked(api.getOrganizations).mockResolvedValue([memberOrganization, organizationB])
    const organizationStore = useOrganizationStore()
    await organizationStore.getAvailableOrganizations()
    vi.mocked(api.getOrganization).mockClear()
    vi.mocked(api.getOrganization).mockRejectedValue(new Error('forbidden'))

    wrapper = mountPage()
    await flushPromises()

    expect(api.getOrganization).not.toHaveBeenCalled()
    expect(harness.toastAdd).not.toHaveBeenCalled()
    expect(organizationStore.loading).toBe(false)
    harness.route.params.id = organizationB.id
  })

  it.each([
    [['read', 'update', 'delete'], true],
    [['read', 'update'], false],
  ])('shows the delete section for organization permissions %j: %s', async (permissions, shown) => {
    const organization = {
      ...organizationA,
      permissions: { organization: permissions },
    } as unknown as Organization
    harness.route.params.id = organization.id
    vi.mocked(api.getOrganizations).mockResolvedValue([organization, organizationB])
    await useOrganizationStore().getAvailableOrganizations()

    wrapper = mountPage()
    await flushPromises()

    expect(wrapper.findComponent(OrganizationDelete).exists()).toBe(shown)
    harness.route.params.id = organizationB.id
  })

  it('only reloads details when the URL organization is already current', async () => {
    harness.route.params.id = organizationA.id
    vi.mocked(api.getOrganizations).mockResolvedValue([organizationA, organizationB])
    const organizationStore = useOrganizationStore()
    await organizationStore.getAvailableOrganizations()
    vi.mocked(api.getOrganizationOrbits).mockClear()

    wrapper = mountPage()
    await flushPromises()

    expect(api.getOrganizationOrbits).not.toHaveBeenCalled()
    expect(api.getOrganization).toHaveBeenLastCalledWith(organizationA.id)
    harness.route.params.id = organizationB.id
  })
})
