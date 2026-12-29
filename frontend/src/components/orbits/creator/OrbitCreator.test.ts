import { mount, flushPromises } from '@vue/test-utils'
import OrbitCreator from './OrbitCreator.vue'
import { assert, describe, it, expect, vi, beforeEach, afterEach } from 'vitest'
import { LuiSelect } from '@luml/lui'
import { RelayKindEnum, RelayStatusEnum, type Relay } from '@/lib/api/relays/interfaces'

const ORGANIZATION_ID = 'aaaaaaaa-aaaa-aaaa-aaaa-aaaaaaaaaaaa'

function makeRelay(id: string, kind: RelayKindEnum, status: RelayStatusEnum): Relay {
  return {
    id,
    organization_id: kind === RelayKindEnum.own ? ORGANIZATION_ID : null,
    label: id,
    base_domain: `${id}.example.com`,
    agent_url: `wss://agents.${id}.example.com`,
    status,
    kind,
    online: true,
    last_seen_at: null,
    connected_agents: 0,
    capabilities: {},
    present_capabilities: [],
    created_at: '2026-10-01T00:00:00Z',
    updated_at: null,
  }
}

const relaysStore = vi.hoisted(() => ({
  relays: [] as Relay[],
  getRelays: vi.fn(),
}))
const createOrbitMock = vi.hoisted(() => vi.fn().mockResolvedValue({}))

vi.mock('@/stores/relays', () => ({
  useRelaysStore: () => relaysStore,
}))

vi.mock('@/stores/buckets', () => ({
  useBucketsStore: () => ({
    getBuckets: vi.fn().mockResolvedValue([]),
    buckets: [{ id: 'bucket-1', bucket_name: 'Bucket One' }],
  }),
}))

vi.mock('@/stores/organization', () => ({
  useOrganizationStore: () => ({
    organizationDetails: {
      id: ORGANIZATION_ID,
      members: [
        {
          user: {
            id: 'bbbbbbbb-bbbb-bbbb-bbbb-bbbbbbbbbbbb',
            full_name: 'Test User',
            email: 'test@example.com',
          },
        },
      ],
    },
  }),
}))

vi.mock('@/stores/orbits', () => ({
  useOrbitsStore: () => ({
    createOrbit: createOrbitMock,
    orbitsList: [],
  }),
}))

vi.mock('@/lib/api', () => ({ api: { agents: { list: async () => [] } } }))
vi.mock('@/stores/user', () => ({
  useUserStore: () => ({
    getUserId: 'cccccccc-cccc-cccc-cccc-cccccccccccc',
  }),
}))

const toastAdd = vi.hoisted(() => vi.fn())
vi.mock('@luml/lui', async (importOriginal) => ({
  ...(await importOriginal<typeof import('@luml/lui')>()),
  useToast: () => ({ add: toastAdd }),
}))

describe('OrbitCreator', () => {
  let wrapper: ReturnType<typeof mountCreator>
  const scrollIntoView = HTMLElement.prototype.scrollIntoView

  function mountCreator() {
    return mount(OrbitCreator, {
      global: {
        stubs: {
          LuiDialog: { props: ['visible'], template: '<div v-if="visible"><slot /></div>' },
          RouterLink: {
            props: ['to'],
            template: '<slot :href="to.name" :navigate="() => {}" />',
          },
        },
      },
      props: { visible: true, organizationId: ORGANIZATION_ID },
    })
  }

  function select(id: string) {
    const select = wrapper
      .findAllComponents(LuiSelect)
      .find((component) => component.find('#' + id).exists())
    assert.isDefined(select)
    return select
  }

  async function submitOrbit(): Promise<void> {
    await wrapper.get('#name').setValue('Test Orbit')
    select('bucket').vm.$emit('update:modelValue', 'bucket-1')
    await wrapper.get('form').trigger('submit')
    await vi.runAllTimersAsync()
  }

  beforeEach(() => {
    vi.useFakeTimers({ toFake: ['setTimeout', 'clearTimeout'] })
    HTMLElement.prototype.scrollIntoView = vi.fn()
    vi.clearAllMocks()
    relaysStore.relays = [
      makeRelay('lab', RelayKindEnum.own, RelayStatusEnum.enabled),
      makeRelay('old', RelayKindEnum.own, RelayStatusEnum.draining),
      makeRelay('eu', RelayKindEnum.managed, RelayStatusEnum.enabled),
    ]
    wrapper = mountCreator()
  })
  afterEach(() => {
    wrapper.unmount()
    HTMLElement.prototype.scrollIntoView = scrollIntoView
    vi.useRealTimers()
  })

  it('creates an orbit with default notifications and no relay', async () => {
    await submitOrbit()
    expect(createOrbitMock).toHaveBeenCalledWith(ORGANIZATION_ID, {
      name: 'Test Orbit',
      members: [],
      agent_ids: [],
      bucket_secret_id: 'bucket-1',
      relay_id: null,
      notify: true,
    })
    expect(wrapper.emitted('created')).toEqual([[{}]])
    expect(wrapper.emitted('update:visible')).toEqual([[false]])
  })

  it('marks required fields on submission and prevents creation', async () => {
    expect(wrapper.get('label[for="name"]').classes()).toContain('required')
    await wrapper.get('form').trigger('submit')
    await vi.runAllTimersAsync()
    expect(wrapper.get('#name').attributes('aria-invalid')).toBe('true')
    expect(wrapper.get('#bucket').attributes('aria-invalid')).toBe('true')
    expect(createOrbitMock).not.toHaveBeenCalled()
  })

  it('assigns a role to the selected member and respects the notification checkbox', async () => {
    const memberId = 'bbbbbbbb-bbbb-bbbb-bbbb-bbbbbbbbbbbb'
    expect(wrapper.find('.members').exists()).toBe(false)
    select('members').vm.$emit('update:modelValue', [memberId])
    await flushPromises()
    expect(wrapper.get('.member-name').text()).toBe('Test User')
    const role = wrapper.get('.members').getComponent(LuiSelect)
    expect(role.props('modelValue')).toBe('member')
    role.vm.$emit('update:modelValue', 'admin')
    await wrapper.get('#notify').trigger('click')
    await submitOrbit()
    expect(createOrbitMock).toHaveBeenCalledWith(
      ORGANIZATION_ID,
      expect.objectContaining({ members: [{ user_id: memberId, role: 'admin' }], notify: false }),
    )
  })

  it('keeps entered data after an API error', async () => {
    createOrbitMock.mockRejectedValueOnce(new Error('API Error'))
    await submitOrbit()
    expect(toastAdd).toHaveBeenCalledWith(expect.objectContaining({ severity: 'error' }))
    expect(wrapper.emitted('update:visible')).toBeUndefined()
    expect(wrapper.get<HTMLInputElement>('#name').element.value).toBe('Test Orbit')
  })

  it('lists enabled relays by label with managed ones marked', () => {
    expect(select('relay').props('options')).toEqual([
      { value: 'lab', label: 'lab' },
      { value: 'eu', label: 'eu (managed)' },
    ])
  })

  it('creates the orbit with the chosen relay', async () => {
    select('relay').vm.$emit('update:modelValue', 'eu')
    await submitOrbit()
    expect(createOrbitMock).toHaveBeenCalledWith(
      ORGANIZATION_ID,
      expect.objectContaining({ relay_id: 'eu' }),
    )
  })

  it('resets the form and loads relays when reopened', async () => {
    await wrapper.get('#name').setValue('New orbit')
    select('members').vm.$emit('update:modelValue', ['member'])
    await wrapper.setProps({ visible: false })
    await wrapper.setProps({ visible: true })
    expect(relaysStore.getRelays).toHaveBeenCalledWith(ORGANIZATION_ID)
    expect(wrapper.get<HTMLInputElement>('#name').element.value).toBe('')
    expect(wrapper.find('.members').exists()).toBe(false)
  })

  it('points to the relays tab when no relay can be used', async () => {
    wrapper.unmount()
    relaysStore.relays = [makeRelay('old', RelayKindEnum.own, RelayStatusEnum.draining)]
    wrapper = mountCreator()
    expect(select('relay').props('options')).toHaveLength(0)
    await select('relay').get('button[aria-label="Show options"]').trigger('click')
    await flushPromises()
    expect(document.querySelector('a[href="organization-relays"]')?.textContent).toContain(
      'Add a relay',
    )
  })

  it('shows no relays hint while a relay can be used', async () => {
    await select('relay').get('button[aria-label="Show options"]').trigger('click')
    await flushPromises()
    expect(document.body.textContent).not.toContain('Add a relay')
  })
})
