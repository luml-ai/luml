import { mount } from '@vue/test-utils'
import { afterEach, describe, expect, it, vi } from 'vitest'
import OrganizationCreateInvite from './OrganizationCreateInvite.vue'

const organization = vi.hoisted(() => ({
  readOnlyReason: null as string | null,
  currentOrganization: { id: 'organization-1' },
  organizationDetails: { members_limit: 3, members: [{}] as object[], invites: [] as object[] },
}))

vi.mock('@/stores/organization', () => ({ useOrganizationStore: () => organization }))
vi.mock('@/stores/invitations', () => ({ useInvitationsStore: () => ({ createInvite: vi.fn() }) }))
vi.mock('@luml/lui', async (importOriginal) => ({
  ...(await importOriginal<typeof import('@luml/lui')>()),
  useToast: () => ({ add: vi.fn() }),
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
        LuiDialog: true,
        LuiButton: {
          props: ['disabled'],
          template: '<button :disabled="disabled"><slot /></button>',
        },
      },
    },
  }).get('button')
}

describe('OrganizationCreateInvite', () => {
  afterEach(() => {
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
})
