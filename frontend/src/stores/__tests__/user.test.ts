import { createPinia, setActivePinia } from 'pinia'
import { beforeEach, describe, expect, it, vi } from 'vitest'

const apiMocks = vi.hoisted(() => ({
  getMe: vi.fn(),
  changePassword: vi.fn(),
  updateUser: vi.fn(),
}))
const invitationsStore = vi.hoisted(() => ({
  getInvitations: vi.fn(),
  getOwnershipTransfers: vi.fn(),
  reset: vi.fn(),
}))
const organizationStore = vi.hoisted(() => ({
  getAvailableOrganizations: vi.fn(),
  reset: vi.fn(),
}))

vi.mock('@/lib/api', () => ({ api: apiMocks }))
vi.mock('@/stores/auth', () => ({ useAuthStore: () => ({ logout: vi.fn() }) }))
vi.mock('@/stores/invitations', () => ({ useInvitationsStore: () => invitationsStore }))
vi.mock('@/stores/organization', () => ({ useOrganizationStore: () => organizationStore }))

import { useUserStore } from '../user'
import type { IUser } from '../user.interfaces'

const user = { id: 'user-1' } as IUser

describe('user store', () => {
  beforeEach(() => {
    setActivePinia(createPinia())
    vi.clearAllMocks()
    apiMocks.getMe.mockResolvedValue(user)
    organizationStore.getAvailableOrganizations.mockResolvedValue(undefined)
    invitationsStore.getOwnershipTransfers.mockResolvedValue(undefined)
  })

  it('loads invitations before organizations', async () => {
    let resolveInvitations = () => {}
    invitationsStore.getInvitations.mockReturnValue(
      new Promise<void>((resolve) => {
        resolveInvitations = resolve
      }),
    )
    const store = useUserStore()

    await store.loadUser()
    await vi.waitFor(() => expect(invitationsStore.getInvitations).toHaveBeenCalledOnce())
    expect(organizationStore.getAvailableOrganizations).not.toHaveBeenCalled()

    resolveInvitations()
    await vi.waitFor(() =>
      expect(organizationStore.getAvailableOrganizations).toHaveBeenCalledOnce(),
    )
  })

  it('loads organizations when invitations fail', async () => {
    invitationsStore.getInvitations.mockRejectedValue(new Error('unavailable'))
    const store = useUserStore()

    await store.loadUser()

    await vi.waitFor(() =>
      expect(organizationStore.getAvailableOrganizations).toHaveBeenCalledOnce(),
    )
  })

  it('loads ownership transfers before organizations', async () => {
    invitationsStore.getInvitations.mockResolvedValue(undefined)
    let resolveTransfers = () => {}
    invitationsStore.getOwnershipTransfers.mockReturnValue(
      new Promise<void>((resolve) => {
        resolveTransfers = resolve
      }),
    )
    const store = useUserStore()

    await store.loadUser()
    await vi.waitFor(() => expect(invitationsStore.getOwnershipTransfers).toHaveBeenCalledOnce())
    expect(organizationStore.getAvailableOrganizations).not.toHaveBeenCalled()

    resolveTransfers()
    await vi.waitFor(() =>
      expect(organizationStore.getAvailableOrganizations).toHaveBeenCalledOnce(),
    )
  })

  it('loads organizations when ownership transfers fail', async () => {
    invitationsStore.getInvitations.mockResolvedValue(undefined)
    invitationsStore.getOwnershipTransfers.mockRejectedValue(new Error('unavailable'))
    const store = useUserStore()

    await store.loadUser()

    await vi.waitFor(() =>
      expect(organizationStore.getAvailableOrganizations).toHaveBeenCalledOnce(),
    )
  })

  it('changes the password through the dedicated endpoint', async () => {
    const store = useUserStore()
    const passwords = {
      current_password: 'current-password',
      new_password: 'new-password',
    }

    await store.changePassword(passwords)

    expect(apiMocks.changePassword).toHaveBeenCalledWith(passwords)
    expect(apiMocks.updateUser).not.toHaveBeenCalled()
  })

  it.each([
    ['EMAIL', false],
    ['GOOGLE', true],
    ['MICROSOFT', true],
  ] as const)('treats %s sign-in as SSO: %s', async (authMethod, expected) => {
    apiMocks.getMe.mockResolvedValue({ ...user, auth_method: authMethod })
    const store = useUserStore()

    await store.loadUser()

    expect(store.isUserLoggedWithSSO).toBe(expected)
  })

  it('tells a profile that could not be loaded from one that is loaded', async () => {
    invitationsStore.getInvitations.mockResolvedValue(undefined)
    apiMocks.getMe.mockRejectedValueOnce(new Error('Network unavailable'))
    const store = useUserStore()
    expect([store.isUserLoaded, store.isUserLoadFailed]).toEqual([false, false])

    await expect(store.loadUser()).rejects.toThrow('Network unavailable')
    expect([store.isUserLoaded, store.isUserLoadFailed]).toEqual([false, true])

    await store.loadUser()
    expect([store.isUserLoaded, store.isUserLoadFailed]).toEqual([true, false])
  })

  it('clears the failure while the profile is requested again', async () => {
    apiMocks.getMe.mockRejectedValueOnce(new Error('Network unavailable'))
    const store = useUserStore()
    await expect(store.loadUser()).rejects.toThrow('Network unavailable')
    apiMocks.getMe.mockReturnValue(new Promise(() => {}))

    store.loadUser()

    expect([store.isUserLoaded, store.isUserLoadFailed]).toEqual([false, false])
  })

  it('keeps the loaded profile when a later refresh fails', async () => {
    invitationsStore.getInvitations.mockResolvedValue(undefined)
    const store = useUserStore()
    await store.loadUser()
    apiMocks.getMe.mockRejectedValueOnce(new Error('Network unavailable'))

    await expect(store.loadUser()).rejects.toThrow('Network unavailable')

    expect([store.isUserLoaded, store.getUserId]).toEqual([true, user.id])
  })

  it('ignores the failure of a request that the reset has abandoned', async () => {
    let failRequest = (_error: Error) => {}
    apiMocks.getMe.mockReturnValue(
      new Promise((_resolve, reject) => {
        failRequest = reject
      }),
    )
    const store = useUserStore()
    const request = store.loadUser()

    store.resetUser()
    failRequest(new Error('Network unavailable'))
    await expect(request).rejects.toThrow('Network unavailable')

    expect([store.isUserLoaded, store.isUserLoadFailed]).toEqual([false, false])
  })
})
