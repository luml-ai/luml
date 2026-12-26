import { flushPromises, mount } from '@vue/test-utils'
import { createPinia, setActivePinia } from 'pinia'
import { beforeEach, describe, expect, it, vi } from 'vitest'
import InvitationsList from '../InvitationsList.vue'
import { useInvitationsStore } from '@/stores/invitations'
import type { Invitation, OwnershipTransfer } from '@/lib/api/api.interfaces'

const addToast = vi.hoisted(() => vi.fn())

vi.mock('@/lib/api', () => ({ api: {} }))
vi.mock('@/stores/organization', () => ({ useOrganizationStore: () => ({}) }))
vi.mock('primevue', async (importOriginal) => ({
  ...(await importOriginal<typeof import('primevue')>()),
  useToast: () => ({ add: addToast }),
}))

const placeholder = 'There are currently no invitations awaiting response.'

function mountList() {
  return mount(InvitationsList, {
    global: {
      stubs: { OwnershipTransferInvitations: true, ProgressSpinner: true, 'd-button': true },
    },
  })
}

describe('InvitationsList placeholder', () => {
  beforeEach(() => {
    setActivePinia(createPinia())
    useInvitationsStore().isLoaded = true
  })

  it('is hidden while an ownership transfer awaits a response', () => {
    useInvitationsStore().ownershipTransfers = [{ id: 'transfer-1' } as OwnershipTransfer]

    expect(mountList().text()).not.toContain(placeholder)
  })

  it('is shown when there are neither invitations nor ownership transfers', () => {
    expect(mountList().find('.placeholder').text()).toBe(placeholder)
  })
})

describe('InvitationsList expired invitation', () => {
  const invitation = {
    id: 'invite-1',
    organization_id: 'organization-1',
    role: 'member',
    created_at: new Date('2026-01-01'),
    organization: { name: 'Acme' },
    invited_by_user: { full_name: 'Owner' },
  } as unknown as Invitation
  const expiredMessage =
    'This invitation has expired. Ask an organization owner or admin to send a new one.'

  beforeEach(() => {
    setActivePinia(createPinia())
    addToast.mockClear()
    useInvitationsStore().isLoaded = true
    useInvitationsStore().invitations = [invitation]
  })

  it.each([
    ['Accept invitation', 'acceptInvitation', 'Failed to accept the invitation'],
    ['Decline invitation', 'rejectInvitation', 'Failed to reject the invitation'],
  ] as const)('explains the expiry when "%s" is refused', async (label, action, fallback) => {
    const store = useInvitationsStore()
    const request = vi.spyOn(store, action)
    const wrapper = mountList()

    request.mockRejectedValueOnce({
      response: { status: 410, data: { detail: expiredMessage } },
    })
    await wrapper.find(`[aria-label="${label}"]`).trigger('click')
    await flushPromises()
    request.mockRejectedValueOnce({
      response: { status: 500, data: { detail: 'Internal Server Error' } },
    })
    await wrapper.find(`[aria-label="${label}"]`).trigger('click')
    await flushPromises()

    expect(addToast.mock.calls.map(([toast]) => toast.detail)).toEqual([expiredMessage, fallback])
  })

  it.each([
    ['Accept invitation', 'acceptInvitation'],
    ['Decline invitation', 'rejectInvitation'],
  ] as const)(
    'tells that the invitation no longer exists when "%s" finds none',
    async (label, action) => {
      const missingMessage = 'Organization invite not found'
      vi.spyOn(useInvitationsStore(), action).mockRejectedValueOnce({
        response: { status: 404, data: { detail: missingMessage } },
      })

      await mountList().find(`[aria-label="${label}"]`).trigger('click')
      await flushPromises()

      expect(addToast.mock.calls.map(([toast]) => toast.detail)).toEqual([missingMessage])
    },
  )
})
