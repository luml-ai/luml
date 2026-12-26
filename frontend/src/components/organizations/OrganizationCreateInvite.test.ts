import { flushPromises, mount } from '@vue/test-utils'
import { afterEach, describe, expect, it, vi } from 'vitest'
import PrimeVue from 'primevue/config'
import OrganizationCreateInvite from './OrganizationCreateInvite.vue'

const organization = vi.hoisted(() => ({
  readOnlyReason: null as string | null,
  currentOrganization: { id: 'organization-1' },
  organizationDetails: { members_limit: 3, members: [{}] as object[], invites: [] as object[] },
}))
const { createInvite, addToast } = vi.hoisted(() => ({ createInvite: vi.fn(), addToast: vi.fn() }))

vi.mock('@/stores/organization', () => ({ useOrganizationStore: () => organization }))
vi.mock('@/stores/invitations', () => ({ useInvitationsStore: () => ({ createInvite }) }))
vi.mock('primevue', async (importOriginal) => ({
  ...(await importOriginal<typeof import('primevue')>()),
  useToast: () => ({ add: addToast }),
}))

function fillMemberSlots() {
  organization.organizationDetails.members = [{}, {}]
  organization.organizationDetails.invites = [{}]
}

function inviteButton() {
  return mount(OrganizationCreateInvite, {
    props: { isOwner: true },
    global: {
      directives: {
        tooltip: (el: HTMLElement, binding: { value: string | null }) => {
          if (binding.value) el.setAttribute('data-tooltip', binding.value)
        },
      },
      stubs: {
        Dialog: true,
        Button: {
          props: ['disabled'],
          template: '<button :disabled="disabled"><slot /></button>',
        },
      },
    },
  }).get('button')
}

describe('OrganizationCreateInvite', () => {
  afterEach(() => {
    vi.unstubAllGlobals()
    organization.readOnlyReason = null
    organization.organizationDetails.members = [{}]
    organization.organizationDetails.invites = []
  })

  it('disables inviting with the read-only reason', () => {
    organization.readOnlyReason = 'The organization is read-only'
    fillMemberSlots()

    const button = inviteButton()

    expect(button.attributes()).toHaveProperty('disabled')
    expect(button.attributes('data-tooltip')).toBe('The organization is read-only')
  })

  it('keeps the member limit message when the organization is not read-only', () => {
    fillMemberSlots()

    const button = inviteButton()

    expect(button.attributes()).not.toHaveProperty('disabled')
    expect(button.attributes('data-tooltip')).toContain('no free member slots')
  })

  it('allows inviting when the organization is neither read-only nor full', () => {
    const button = inviteButton()

    expect(button.attributes()).not.toHaveProperty('disabled')
    expect(button.attributes('data-tooltip')).toBeUndefined()
  })

  it('shows the wait time when creating an invitation is rate limited', async () => {
    vi.stubGlobal('matchMedia', () => ({
      matches: false,
      addEventListener: vi.fn(),
      removeEventListener: vi.fn(),
    }))
    createInvite.mockRejectedValue({
      message: 'Request failed with status code 429',
      response: {
        status: 429,
        headers: { 'retry-after': '2400' },
        data: { detail: 'Too many requests' },
      },
    })
    const wrapper = mount(OrganizationCreateInvite, {
      props: { isOwner: true },
      global: {
        plugins: [PrimeVue],
        directives: { tooltip: () => {} },
        stubs: { Dialog: { template: '<div><slot /><slot name="footer" /></div>' } },
      },
    })

    await wrapper.get('input[name="email"]').setValue('ann@example.com')
    await wrapper.get('form').trigger('submit')
    await flushPromises()

    expect(createInvite).toHaveBeenCalledExactlyOnceWith('organization-1', {
      email: 'ann@example.com',
      role: 'member',
    })
    expect(addToast).toHaveBeenCalledExactlyOnceWith(
      expect.objectContaining({
        severity: 'error',
        detail: 'Too many requests. Try again in 40 minutes.',
      }),
    )
    wrapper.unmount()
  })
})
