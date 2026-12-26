import { flushPromises, mount, type VueWrapper } from '@vue/test-utils'
import { afterEach, beforeEach, describe, expect, it, vi } from 'vitest'
import OrganizationMembers from './OrganizationMembers.vue'
import { orbie } from '@/stories/agents/fixtures'

const mocks = vi.hoisted(() => ({ list: vi.fn(), toast: vi.fn() }))
const organizationStore = vi.hoisted(() => ({
  currentOrganization: {
    id: 'organization-1',
    role: 'member',
    permissions: { agent: ['list'] },
  },
  organizationDetails: null,
  readOnlyReason: null,
}))

vi.mock('@/lib/api', () => ({ api: { agents: { list: mocks.list } } }))
vi.mock('@/stores/organization', () => ({ useOrganizationStore: () => organizationStore }))
vi.mock('@/stores/user', () => ({ useUserStore: () => ({ getUserId: 'user-1' }) }))
vi.mock('primevue', async (importOriginal) => ({
  ...(await importOriginal<typeof import('primevue')>()),
  useToast: () => ({ add: mocks.toast }),
}))

const agent = { ...orbie, organization_id: 'organization-1' }
const tooManyRequests = {
  message: 'Request failed with status code 429',
  response: {
    status: 429,
    headers: { 'retry-after': '30' },
    data: { detail: 'Too many requests' },
  },
}
const waitToast = expect.objectContaining({
  severity: 'error',
  detail: 'Too many requests. Try again in 30 seconds.',
})

describe('OrganizationMembers agents refresh', () => {
  let wrapper: VueWrapper | undefined

  beforeEach(() => {
    vi.useFakeTimers()
  })

  afterEach(() => {
    wrapper?.unmount()
    wrapper = undefined
    vi.useRealTimers()
  })

  async function mountMembers() {
    wrapper = mount(OrganizationMembers, {
      global: {
        stubs: { RouterLink: { template: '<a><slot /></a>' } },
        directives: { tooltip: () => undefined },
      },
    })
    await flushPromises()
    return wrapper
  }

  it('shows the wait in the table when the first load is refused and loads after Retry-After', async () => {
    mocks.list.mockRejectedValueOnce(tooManyRequests).mockResolvedValue([agent])
    const members = await mountMembers()

    expect(members.get('[role="status"]').text()).toBe(
      'Too many requests. Try again in 30 seconds.',
    )
    expect(mocks.toast).not.toHaveBeenCalled()

    await vi.advanceTimersByTimeAsync(29_999)
    expect(mocks.list).toHaveBeenCalledOnce()

    await vi.advanceTimersByTimeAsync(1)
    expect(mocks.list).toHaveBeenCalledTimes(2)
    expect(members.text()).toContain(agent.name)
    expect(members.find('[role="status"]').exists()).toBe(false)
  })

  it('shows the wait once when a refresh is refused and sends nothing until Retry-After', async () => {
    mocks.list
      .mockResolvedValueOnce([agent])
      .mockRejectedValueOnce(tooManyRequests)
      .mockResolvedValue([agent])
    const members = await mountMembers()

    await vi.advanceTimersByTimeAsync(10_000)
    expect(mocks.list).toHaveBeenCalledTimes(2)
    expect(mocks.toast).toHaveBeenCalledExactlyOnceWith(waitToast)
    expect(members.text()).toContain(agent.name)

    await vi.advanceTimersByTimeAsync(29_999)
    expect(mocks.list).toHaveBeenCalledTimes(2)

    await vi.advanceTimersByTimeAsync(1)
    expect(mocks.list).toHaveBeenCalledTimes(3)
    expect(mocks.toast).toHaveBeenCalledOnce()
  })

  it('keeps refreshing on the interval after another failure without a message', async () => {
    mocks.list
      .mockResolvedValueOnce([agent])
      .mockRejectedValueOnce({ message: 'Network Error' })
      .mockResolvedValue([agent])
    await mountMembers()

    await vi.advanceTimersByTimeAsync(20_000)

    expect(mocks.list).toHaveBeenCalledTimes(3)
    expect(mocks.toast).not.toHaveBeenCalled()
  })

  it('stops refreshing when the page is left', async () => {
    mocks.list.mockResolvedValue([agent])
    const members = await mountMembers()

    members.unmount()
    wrapper = undefined
    await vi.advanceTimersByTimeAsync(60_000)

    expect(mocks.list).toHaveBeenCalledOnce()
  })
})
