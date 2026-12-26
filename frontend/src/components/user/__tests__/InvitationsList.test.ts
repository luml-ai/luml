import { flushPromises, mount } from '@vue/test-utils'
import { createPinia, setActivePinia } from 'pinia'
import { beforeEach, describe, expect, it, vi } from 'vitest'
import InvitationsList from '../InvitationsList.vue'
import { useInvitationsStore } from '@/stores/invitations'
import type { Invitation, OwnershipTransfer } from '@/lib/api/api.interfaces'

const { api, addToast } = vi.hoisted(() => ({
  api: { acceptInvitation: vi.fn() },
  addToast: vi.fn(),
}))

vi.mock('@/lib/api', () => ({ api }))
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

describe('InvitationsList accepting an invitation', () => {
  beforeEach(() => {
    setActivePinia(createPinia())
    const store = useInvitationsStore()
    store.isLoaded = true
    store.invitations = [
      {
        id: 'invitation-1',
        organization_id: 'organization-1',
        organization: { name: 'Acme' },
        role: 'member',
        invited_by_user: { full_name: 'Ann' },
        created_at: '2026-12-01T10:00:00Z',
      } as Invitation,
    ]
  })

  async function accept() {
    const wrapper = mountList()
    await wrapper.get('[aria-label="Accept invitation"]').trigger('click')
    await flushPromises()
    return wrapper
  }

  it('shows the wait when the session refresh behind it is rate limited', async () => {
    api.acceptInvitation.mockRejectedValue({
      message: 'Request failed with status code 429',
      response: {
        status: 429,
        headers: { 'retry-after': '30' },
        data: { detail: 'Too many requests' },
      },
    })

    await accept()

    expect(api.acceptInvitation).toHaveBeenCalledExactlyOnceWith('invitation-1')
    expect(addToast).toHaveBeenCalledExactlyOnceWith(
      expect.objectContaining({
        severity: 'error',
        detail: 'Too many requests. Try again in 30 seconds.',
      }),
    )
    expect(useInvitationsStore().invitations).toHaveLength(1)
  })

  it('keeps its own text when accepting fails for another reason', async () => {
    api.acceptInvitation.mockRejectedValue({
      message: 'Request failed with status code 500',
      response: { status: 500, headers: {}, data: { detail: 'Internal Server Error' } },
    })

    await accept()

    expect(addToast).toHaveBeenCalledExactlyOnceWith(
      expect.objectContaining({ severity: 'error', detail: 'Failed to accept the invitation' }),
    )
  })
})
