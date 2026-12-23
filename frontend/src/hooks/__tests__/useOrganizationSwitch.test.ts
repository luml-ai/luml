import { beforeEach, describe, expect, it, vi } from 'vitest'
import { useOrganizationSwitch } from '../useOrganizationSwitch'

const mocks = vi.hoisted(() => ({
  push: vi.fn(),
  switchOrganization: vi.fn(),
  route: {
    name: 'collection' as string,
    params: {} as Record<string, string>,
    matched: [] as { name: string }[],
  },
  orbits: { orbitsList: [] as { id: string }[] },
}))

vi.mock('vue-router', () => ({
  useRouter: () => ({ push: mocks.push }),
  useRoute: () => mocks.route,
}))
vi.mock('@/stores/organization', () => ({
  useOrganizationStore: () => ({ switchOrganization: mocks.switchOrganization }),
}))
vi.mock('@/stores/orbits', () => ({ useOrbitsStore: () => mocks.orbits }))

describe('useOrganizationSwitch', () => {
  beforeEach(() => {
    vi.resetAllMocks()
    mocks.orbits.orbitsList = [{ id: 'orbit-b' }]
  })

  it('moves a page of another organization into the first orbit of the selected one', async () => {
    mocks.route.name = 'collection'
    mocks.route.params = { organizationId: 'org-a', id: 'orbit-a', collectionId: 'collection-a' }
    mocks.route.matched = [{ name: 'collection' }]
    const calls: string[] = []
    mocks.switchOrganization.mockImplementation(async () => {
      calls.push('switch')
    })
    mocks.push.mockImplementation(async () => {
      calls.push('push')
    })

    await useOrganizationSwitch().switchOrganization('org-b')

    expect(mocks.switchOrganization).toHaveBeenCalledWith('org-b')
    expect(mocks.push).toHaveBeenCalledWith({
      name: 'orbit-collections',
      params: { organizationId: 'org-b', id: 'orbit-b' },
    })
    expect(calls).toEqual(['switch', 'push'])
  })

  it('opens setup when the selected organization has no orbit', async () => {
    mocks.route.name = 'orbit-deployments'
    mocks.route.params = { organizationId: 'org-a', id: 'orbit-a' }
    mocks.route.matched = [{ name: 'orbit-deployments' }]
    mocks.orbits.orbitsList = []

    await useOrganizationSwitch().switchOrganization('org-b')

    expect(mocks.push).toHaveBeenCalledWith({ name: 'setup', query: { tab: 'deployments' } })
  })

  it('keeps the organization page and swaps its organization', async () => {
    mocks.route.name = 'organization'
    mocks.route.params = { id: 'org-a' }
    mocks.route.matched = [{ name: 'organization' }]

    await useOrganizationSwitch().switchOrganization('org-b')

    expect(mocks.push).toHaveBeenCalledWith({ name: 'organization', params: { id: 'org-b' } })
  })

  it('opens Members when switching organization from an agent profile', async () => {
    mocks.route.name = 'agent-profile'
    mocks.route.params = { organizationId: 'org-a', agentId: 'agent-a' }
    mocks.route.matched = [{ name: 'agent-profile' }]

    await useOrganizationSwitch().switchOrganization('org-b')

    expect(mocks.push).toHaveBeenCalledWith({
      name: 'organization-members',
      params: { id: 'org-b' },
    })
  })

  it('stays on a page that belongs to no organization', async () => {
    mocks.route.name = 'home'
    mocks.route.params = {}
    mocks.route.matched = [{ name: 'home' }]

    await useOrganizationSwitch().switchOrganization('org-b')

    expect(mocks.switchOrganization).toHaveBeenCalledWith('org-b')
    expect(mocks.push).not.toHaveBeenCalled()
  })
})
