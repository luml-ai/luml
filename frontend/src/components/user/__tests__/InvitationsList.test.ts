import { flushPromises, mount } from '@vue/test-utils'
import { createPinia, setActivePinia } from 'pinia'
import { beforeEach, describe, expect, it, vi } from 'vitest'
import InvitationsList from '../InvitationsList.vue'
import { useInvitationsStore } from '@/stores/invitations'
import type { Invitation, ITerms, OwnershipTransfer } from '@/lib/api/api.interfaces'

const getTerms = vi.hoisted(() => vi.fn())

vi.mock('@/lib/api', () => ({ api: { getTerms } }))
vi.mock('@/stores/organization', () => ({ useOrganizationStore: () => ({}) }))
vi.mock('primevue', async (importOriginal) => ({
  ...(await importOriginal<typeof import('primevue')>()),
  useToast: () => ({ add: vi.fn() }),
}))

const placeholder = 'There are currently no invitations awaiting response.'
const TERMS: ITerms = {
  version: '2026-12-06',
  terms_url: 'https://example.com/terms',
  privacy_policy_url: 'https://example.com/privacy',
}
const INVITATION = {
  id: 'invitation-1',
  organization_id: 'organization-1',
  role: 'member',
  created_at: '2026-12-01T10:00:00Z',
  organization: { name: 'Acme' },
  invited_by_user: { full_name: 'Inviting Person' },
} as Invitation

async function mountList() {
  const list = mount(InvitationsList, {
    global: {
      stubs: { OwnershipTransferInvitations: true, ProgressSpinner: true, 'd-button': true },
    },
  })
  await flushPromises()
  return list
}

describe('InvitationsList placeholder', () => {
  beforeEach(() => {
    setActivePinia(createPinia())
    vi.resetAllMocks()
    getTerms.mockResolvedValue(null)
    useInvitationsStore().isLoaded = true
  })

  it('is hidden while an ownership transfer awaits a response', async () => {
    useInvitationsStore().ownershipTransfers = [{ id: 'transfer-1' } as OwnershipTransfer]

    expect((await mountList()).text()).not.toContain(placeholder)
  })

  it('is shown when there are neither invitations nor ownership transfers', async () => {
    expect((await mountList()).find('.placeholder').text()).toBe(placeholder)
  })
})

describe('InvitationsList agreement line', () => {
  beforeEach(() => {
    setActivePinia(createPinia())
    vi.resetAllMocks()
    getTerms.mockResolvedValue(TERMS)
    useInvitationsStore().isLoaded = true
  })

  it('follows the list and links the agreement to the Terms, without a checkbox', async () => {
    useInvitationsStore().invitations = [INVITATION]

    const list = await mountList()

    const line = list.get('.table + .agreement')
    expect(line.text().replace(/\s+/g, ' ')).toBe(
      'Work in an organization you join is covered by its agreement with LUML.',
    )
    const link = line.get('a')
    expect(link.text()).toBe('agreement with LUML')
    expect(link.attributes('href')).toBe(TERMS.terms_url)
    expect(list.find('input[type="checkbox"]').exists()).toBe(false)
  })

  it('is hidden when no Terms are set up', async () => {
    getTerms.mockResolvedValue(null)
    useInvitationsStore().invitations = [INVITATION]

    const list = await mountList()

    expect(list.find('.table').exists()).toBe(true)
    expect(list.find('.agreement').exists()).toBe(false)
  })

  it('is hidden when there is no invitation to accept', async () => {
    const list = await mountList()

    expect(list.find('.agreement').exists()).toBe(false)
    expect(list.find('.placeholder').text()).toBe(placeholder)
  })
})
