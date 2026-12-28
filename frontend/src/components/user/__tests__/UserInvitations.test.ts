import { mount } from '@vue/test-utils'
import { createPinia, setActivePinia } from 'pinia'
import { afterEach, beforeEach, describe, expect, it, vi } from 'vitest'
import { reactive } from 'vue'
import UserInvitations from '../UserInvitations.vue'
import { useInvitationsStore } from '@/stores/invitations'
import type { Invitation, OwnershipTransfer } from '@/lib/api/api.interfaces'

const route = reactive({ name: 'home' as string, query: {} as Record<string, string> })

vi.mock('vue-router', () => ({ useRoute: () => route, useRouter: () => ({ replace: vi.fn() }) }))
vi.mock('@/lib/api', () => ({ api: {} }))
vi.mock('@/stores/organization', () => ({ useOrganizationStore: () => ({}) }))

function mountInvitations() {
  return mount(UserInvitations, {
    global: { stubs: { InvitationsList: true, Dialog: true, 'd-button': true } },
  })
}

function mountOpenedInvitations() {
  return mount(UserInvitations, {
    global: {
      stubs: {
        InvitationsList: true,
        'd-button': true,
        Dialog: { template: '<div><slot /></div>' },
        Message: { template: '<div class="message"><slot /></div>' },
      },
    },
  })
}

describe('UserInvitations bell', () => {
  beforeEach(() => {
    setActivePinia(createPinia())
    route.name = 'home'
    route.query = {}
  })

  it('lights up for an ownership transfer without organization invitations', () => {
    useInvitationsStore().ownershipTransfers = [{ id: 'transfer-1' } as OwnershipTransfer]

    expect(mountInvitations().find('.user-notification__circle').exists()).toBe(true)
  })

  it('lights up for an organization invitation', () => {
    useInvitationsStore().invitations = [{ id: 'invitation-1' } as Invitation]

    expect(mountInvitations().find('.user-notification__circle').exists()).toBe(true)
  })

  it('stays dark when nothing awaits a response', () => {
    expect(mountInvitations().find('.user-notification__circle').exists()).toBe(false)
  })
})

describe('UserInvitations expired link notice', () => {
  const expiredNotice =
    'This invitation has expired. Ask an organization owner or admin to send a new one.'
  const expiresAt = 1_800_000_000

  beforeEach(() => {
    setActivePinia(createPinia())
    vi.useFakeTimers()
    route.name = 'invitations'
    route.query = { expires: String(expiresAt) }
  })

  afterEach(() => {
    vi.useRealTimers()
  })

  it.each([
    ['at the moment the invitation expires', expiresAt * 1000],
    ['long after the invitation expired', (expiresAt + 86_400) * 1000],
  ])('is shown when the link is opened %s', (_, now) => {
    vi.setSystemTime(now)

    expect(mountOpenedInvitations().find('.message').text()).toBe(expiredNotice)
  })

  it('is hidden while the invitation can still be accepted', () => {
    vi.setSystemTime(expiresAt * 1000 - 1)

    expect(mountOpenedInvitations().find('.message').exists()).toBe(false)
  })

  it.each([
    ['carries no expiry time', {}],
    ['carries a broken expiry time', { expires: 'soon' }],
  ])('is hidden when the link %s', (_, query) => {
    vi.setSystemTime((expiresAt + 86_400) * 1000)
    route.query = query

    expect(mountOpenedInvitations().find('.message').exists()).toBe(false)
  })

  it('is hidden when the invitation center is opened from another page', () => {
    vi.setSystemTime((expiresAt + 86_400) * 1000)
    route.name = 'home'

    expect(mountOpenedInvitations().find('.message').exists()).toBe(false)
  })
})
