import { flushPromises, shallowMount } from '@vue/test-utils'
import { reactive } from 'vue'
import { beforeEach, expect, it, vi } from 'vitest'
import LayoutHeader from '../LayoutHeader.vue'
import OrganizationManagePopover from '../../organizations/OrganizationManagePopover.vue'
import OrbitManagePopover from '../../orbits/OrbitManagePopover.vue'

const mocks = vi.hoisted(() => ({
  read: vi.fn(),
  refresh: vi.fn(),
  refreshDetails: vi.fn(),
  toast: vi.fn(),
}))
const route = reactive({
  fullPath: '/organization/example',
  meta: {} as { lockedOrganization?: boolean },
})
const organization = reactive({
  currentOrganization: { id: 'example', name: 'Example' } as { id: string; name?: string } | null,
})
const session = reactive({ isAuth: true, userId: 'previous-owner' as string | undefined })
const terms = reactive({
  terms: null as { version: string } | null,
  status: 'loaded' as 'idle' | 'loading' | 'loaded' | 'failed',
})
vi.mock('vue-router', () => ({ useRoute: () => route }))
vi.mock('@/lib/api', () => ({ api: { readOwnershipTransferNotices: mocks.read } }))
vi.mock('@/stores/auth', () => ({
  useAuthStore: () => ({
    get isAuth() {
      return session.isAuth
    },
  }),
}))
vi.mock('@/stores/user', () => ({
  useUserStore: () => ({
    get getUserId() {
      return session.userId
    },
    get isUserLoaded() {
      return !!session.userId
    },
  }),
}))
vi.mock('@/stores/terms', () => ({ useTermsStore: () => terms }))
vi.mock('@/stores/organization', () => ({
  useOrganizationStore: () => ({
    get currentOrganization() {
      return organization.currentOrganization
    },
    getAvailableOrganizations: mocks.refresh,
    getOrganizationDetails: mocks.refreshDetails,
  }),
}))
vi.mock('primevue', async (importOriginal) => ({
  ...(await importOriginal<typeof import('primevue')>()),
  useToast: () => ({ add: mocks.toast }),
}))

beforeEach(() => {
  vi.resetAllMocks()
  route.fullPath = '/organization/example'
  route.meta = {}
  organization.currentOrganization = { id: 'example', name: 'Example' }
  session.isAuth = true
  session.userId = 'previous-owner'
  terms.terms = null
  terms.status = 'loaded'
})

const acceptedNotice = {
  status: 'accepted',
  organization_name: 'Example',
  recipient_email: 'new@example.com',
}

function heldRead() {
  let answer: (notices: (typeof acceptedNotice)[]) => void = () => {}
  mocks.read.mockReturnValueOnce(
    new Promise((resolve) => {
      answer = resolve
    }),
  )
  mocks.read.mockResolvedValue([])
  return (notices: (typeof acceptedNotice)[]) => answer(notices)
}

function mountHeader() {
  return shallowMount(LayoutHeader, {
    global: { stubs: { RouterLink: true, 'd-button': true } },
  })
}
it('shows the previous owner the result once and refreshes their role', async () => {
  mocks.read
    .mockResolvedValueOnce([
      { status: 'accepted', organization_name: 'Example', recipient_email: 'new@example.com' },
    ])
    .mockResolvedValue([])
  const wrapper = shallowMount(LayoutHeader, {
    global: { stubs: { RouterLink: true, 'd-button': true } },
  })
  await flushPromises()
  expect(mocks.toast).toHaveBeenCalledWith(
    expect.objectContaining({ detail: 'Ownership of Example was transferred to new@example.com' }),
  )
  expect(mocks.refresh).toHaveBeenCalledOnce()
  expect(mocks.refreshDetails).toHaveBeenCalledExactlyOnceWith('example')
  expect(mocks.toast).toHaveBeenCalledOnce()
  wrapper.unmount()
})

it('reads the notices once per organization instead of on every navigation', async () => {
  mocks.read.mockResolvedValue([])
  const wrapper = shallowMount(LayoutHeader, {
    global: { stubs: { RouterLink: true, 'd-button': true } },
  })
  await flushPromises()
  route.fullPath = '/organization/example/orbits'
  await flushPromises()
  route.fullPath = '/organization/example/orbits?tab=members'
  await flushPromises()
  expect(mocks.read).toHaveBeenCalledExactlyOnceWith('example')
  organization.currentOrganization = { id: 'other' }
  await flushPromises()
  expect(mocks.read).toHaveBeenCalledTimes(2)
  expect(mocks.read).toHaveBeenLastCalledWith('other')
  wrapper.unmount()
})

it('refreshes the closed transfer after a decline while staying in the organization', async () => {
  mocks.read.mockResolvedValue([
    { status: 'declined', organization_name: 'Example', recipient_email: 'new@example.com' },
  ])
  const wrapper = shallowMount(LayoutHeader, {
    global: { stubs: { RouterLink: true, 'd-button': true } },
  })
  await flushPromises()
  expect(mocks.toast).toHaveBeenCalledWith(
    expect.objectContaining({ detail: 'new@example.com declined the ownership transfer' }),
  )
  expect(mocks.refreshDetails).toHaveBeenCalledExactlyOnceWith('example')
  expect(route.fullPath).toBe('/organization/example')
  wrapper.unmount()
})

it('does not refresh organization details when there are no result notices', async () => {
  mocks.read.mockResolvedValue([])
  const wrapper = shallowMount(LayoutHeader, {
    global: { stubs: { RouterLink: true, 'd-button': true } },
  })
  await flushPromises()
  expect(mocks.refreshDetails).not.toHaveBeenCalled()
  expect(mocks.refresh).not.toHaveBeenCalled()
  expect(mocks.toast).not.toHaveBeenCalled()
  wrapper.unmount()
})

it('shows nothing when the session ended while the notices were read', async () => {
  const answer = heldRead()
  const wrapper = mountHeader()
  session.isAuth = false
  session.userId = undefined
  answer([acceptedNotice])
  await flushPromises()
  expect(mocks.toast).not.toHaveBeenCalled()
  expect(mocks.refresh).not.toHaveBeenCalled()
  expect(mocks.refreshDetails).not.toHaveBeenCalled()
  wrapper.unmount()
})

it('shows nothing to another user who signed in while the notices were read', async () => {
  const answer = heldRead()
  const wrapper = mountHeader()
  session.userId = 'next-user'
  answer([acceptedNotice])
  await flushPromises()
  expect(mocks.toast).not.toHaveBeenCalled()
  expect(mocks.refreshDetails).not.toHaveBeenCalled()
  wrapper.unmount()
})

it('does not refresh an organization that is no longer selected when its notice arrives', async () => {
  const answer = heldRead()
  const wrapper = mountHeader()
  organization.currentOrganization = { id: 'other' }
  await flushPromises()
  answer([{ ...acceptedNotice, status: 'declined' }])
  await flushPromises()
  expect(mocks.toast).toHaveBeenCalledWith(
    expect.objectContaining({ detail: 'new@example.com declined the ownership transfer' }),
  )
  expect(mocks.refreshDetails).not.toHaveBeenCalled()
  wrapper.unmount()
})

it('shows the organization and orbit switchers on an ordinary page', async () => {
  mocks.read.mockResolvedValue([])
  const wrapper = mountHeader()
  await flushPromises()
  expect(wrapper.findComponent(OrganizationManagePopover).exists()).toBe(true)
  expect(wrapper.find('.separator').exists()).toBe(true)
  expect(wrapper.findComponent(OrbitManagePopover).exists()).toBe(true)
  expect(wrapper.find('.locked-organization').exists()).toBe(false)
  wrapper.unmount()
})

it('shows the current organization as plain text on a page that locks the organization', async () => {
  mocks.read.mockResolvedValue([])
  route.meta = { lockedOrganization: true }
  const wrapper = mountHeader()
  await flushPromises()
  const locked = wrapper.find('.locked-organization')
  expect(locked.text()).toBe('Example')
  expect(locked.find('button').exists()).toBe(false)
  expect(wrapper.findComponent(OrganizationManagePopover).exists()).toBe(false)
  expect(wrapper.find('.separator').exists()).toBe(false)
  expect(wrapper.findComponent(OrbitManagePopover).exists()).toBe(false)
  wrapper.unmount()
})

it('shows no organization on a page that locks the organization to a visitor who is not signed in', async () => {
  route.meta = { lockedOrganization: true }
  session.isAuth = false
  organization.currentOrganization = null
  const wrapper = mountHeader()
  await flushPromises()
  expect(wrapper.find('.locked-organization').exists()).toBe(false)
  expect(wrapper.findComponent(OrganizationManagePopover).exists()).toBe(false)
  expect(wrapper.findComponent(OrbitManagePopover).exists()).toBe(false)
  wrapper.unmount()
})

it.each<{ name: string; status: 'loading' | 'loaded' | 'failed'; version: string | null }>([
  { name: 'the Terms are set up', status: 'loaded', version: '2026-12-06' },
  { name: 'the Terms are still loading', status: 'loading', version: null },
  { name: 'the Terms cannot be loaded', status: 'failed', version: null },
])(
  'shows no switchers to a signed-in user without a profile when $name',
  async ({ status, version }) => {
    session.userId = undefined
    organization.currentOrganization = null
    terms.status = status
    terms.terms = version ? { version } : null
    const wrapper = mountHeader()
    await flushPromises()
    expect(wrapper.find('.logo-group').exists()).toBe(false)
    expect(wrapper.findComponent(OrganizationManagePopover).exists()).toBe(false)
    expect(wrapper.findComponent(OrbitManagePopover).exists()).toBe(false)

    session.userId = 'previous-owner'
    await flushPromises()
    expect(wrapper.findComponent(OrganizationManagePopover).exists()).toBe(true)
    expect(wrapper.findComponent(OrbitManagePopover).exists()).toBe(true)
    wrapper.unmount()
  },
)

it('keeps the switchers for a signed-in user without a profile when the Terms are not set up', async () => {
  session.userId = undefined
  organization.currentOrganization = null
  const wrapper = mountHeader()
  await flushPromises()
  expect(wrapper.findComponent(OrganizationManagePopover).exists()).toBe(true)
  expect(wrapper.findComponent(OrbitManagePopover).exists()).toBe(true)
  wrapper.unmount()
})
