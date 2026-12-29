import { mount, flushPromises } from '@vue/test-utils'
import { assert, describe, it, expect, vi, beforeEach, afterEach } from 'vitest'
import { LuiSelect } from '@luml/lui'
import OrbitSettingsDialog from './OrbitEditor.vue'
import { OrbitRoleEnum } from '../orbits.interfaces'
import { PermissionEnum, type Orbit } from '@/lib/api/api.interfaces'
import { RelayKindEnum, RelayStatusEnum, type Relay } from '@/lib/api/relays/interfaces'

const ORGANIZATION_ID = 'org-1111-aaaa-bbbb-cccc-000000000001'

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

vi.mock('@/stores/relays', () => ({
  useRelaysStore: () => relaysStore,
}))

const updateOrbitMock = vi.fn().mockResolvedValue({})
const deleteOrbitMock = vi.fn().mockResolvedValue({})
const toastAddMock = vi.fn()
const confirmRequireMock = vi.fn()

vi.mock('@/stores/buckets', () => ({
  useBucketsStore: () => ({
    buckets: [{ id: 'bucket-1111-aaaa-bbbb-cccc-000000000001', bucket_name: 'Bucket One' }],
    getBuckets: vi.fn(),
  }),
}))

vi.mock('@/stores/orbits', () => ({
  useOrbitsStore: () => ({
    updateOrbit: updateOrbitMock,
    deleteOrbit: deleteOrbitMock,
  }),
}))

vi.mock('@luml/lui', async (importOriginal) => {
  const actual = (await importOriginal()) as Record<string, unknown>
  return {
    ...actual,
    useToast: () => ({ add: toastAddMock }),
    useConfirm: () => ({ require: confirmRequireMock }),
  }
})

describe('OrbitSettingsDialog', () => {
  let wrapper: ReturnType<typeof mountEditor>

  const orbit: Orbit = {
    id: 'orbit-aaaa-bbbb-cccc-dddd-000000000001',
    name: 'Test Orbit',
    organization_id: ORGANIZATION_ID,
    total_members: 10,
    created_at: new Date(),
    updated_at: null,
    bucket_secret_id: 'bucket-1111-aaaa-bbbb-cccc-000000000001',
    relay_id: 'old',
    total_collections: 5,
    role: OrbitRoleEnum.member,
    total_artifacts: 0,
    permissions: {
      orbit: PermissionEnum.delete,
      orbit_user: [PermissionEnum.read],
      artifact: PermissionEnum.create,
      collection: PermissionEnum.create,
      track: PermissionEnum.create,
    },
  }

  function mountEditor() {
    return mount(OrbitSettingsDialog, {
      global: {
        stubs: {
          LuiDialog: {
            template:
              '<div v-if="visible"><slot name="header" /><slot /><slot name="footer" /></div>',
            props: ['visible'],
          },
          RouterLink: {
            props: ['to'],
            template: '<slot :href="to.name" :navigate="() => {}" />',
          },
        },
      },
      props: { orbit, visible: true },
    })
  }

  function relaySelect() {
    const select = wrapper
      .findAllComponents(LuiSelect)
      .find((component) => component.find('#relay').exists())
    assert.isDefined(select)
    return select
  }

  async function submitOrbit(): Promise<void> {
    await wrapper.get('form#orbit-edit-form').trigger('submit')
    await vi.runAllTimersAsync()
  }

  beforeEach(() => {
    vi.useFakeTimers({ toFake: ['setTimeout', 'clearTimeout'] })
    vi.clearAllMocks()
    relaysStore.relays = [
      makeRelay('lab', RelayKindEnum.own, RelayStatusEnum.enabled),
      makeRelay('old', RelayKindEnum.own, RelayStatusEnum.draining),
      makeRelay('eu', RelayKindEnum.managed, RelayStatusEnum.enabled),
    ]
    wrapper = mountEditor()
  })

  afterEach(() => {
    wrapper.unmount()
    vi.useRealTimers()
  })

  it('renders dialog with initial values', async () => {
    await flushPromises()
    expect(wrapper.find('input#name').exists()).toBe(true)
    expect((wrapper.find('input#name').element as HTMLInputElement).value).toBe('Test Orbit')
    expect(wrapper.find('input#bucket').exists()).toBe(true)
    expect((wrapper.find('input#bucket').element as HTMLInputElement).value).toBe('Bucket One')
  })

  it('submits form and calls updateOrbit with edited values', async () => {
    await flushPromises()
    const nameInput = wrapper.find('input#name')
    await nameInput.setValue('New Orbit Name')
    await submitOrbit()

    expect(updateOrbitMock).toHaveBeenCalledTimes(1)
    expect(updateOrbitMock).toHaveBeenCalledWith(
      orbit.organization_id,
      expect.objectContaining({
        id: orbit.id,
        name: 'New Orbit Name',
        bucket_secret_id: orbit.bucket_secret_id,
      }),
    )
    expect(toastAddMock).toHaveBeenCalled()
  })

  it('shows delete button when user has delete permission', async () => {
    await flushPromises()

    expect(wrapper.text()).toContain('Delete Orbit')
  })

  it('renders without the delete action when the orbit has no permissions', async () => {
    await wrapper.setProps({ orbit: { ...orbit, permissions: null } as unknown as Orbit })
    await flushPromises()

    expect(wrapper.find('input#name').exists()).toBe(true)
    expect(wrapper.text()).not.toContain('Delete Orbit')
  })

  it('handles delete orbit action', async () => {
    await flushPromises()
    const deleteButton = wrapper
      .findAll('button')
      .find((button) => button.text() === 'Delete Orbit')
    assert.isDefined(deleteButton)
    await deleteButton.trigger('click')
    await flushPromises()
    expect(confirmRequireMock).toHaveBeenCalledTimes(1)
    const confirmOptions = confirmRequireMock.mock.calls[0][0]
    await confirmOptions.accept()
    await flushPromises()

    expect(deleteOrbitMock).toHaveBeenCalledWith(orbit.organization_id, orbit.id)
  })

  it('disables bucket select field', async () => {
    await flushPromises()

    const bucketSelect = wrapper.find('input#bucket')
    expect(bucketSelect.exists()).toBe(true)
    expect(bucketSelect.attributes('disabled')).toBeDefined()
  })

  it('shows support message for bucket changes', async () => {
    await flushPromises()
    const text = wrapper.text()
    expect(text).toContain('Please contact')
    expect(text).toContain('Support')
    expect(text).toContain('to change the bucket')
  })

  it('handles form submission error', async () => {
    updateOrbitMock.mockRejectedValueOnce(new Error('API Error'))

    await flushPromises()
    await submitOrbit()

    expect(updateOrbitMock).toHaveBeenCalled()
    expect(toastAddMock).toHaveBeenCalled()
  })

  it('shows the assigned draining relay as the current value marked as draining', async () => {
    await flushPromises()
    expect(
      relaySelect()
        .props('options')
        .map((option) => option.label),
    ).toEqual(['lab', 'old (draining)', 'eu (managed)'])
    expect(wrapper.get<HTMLInputElement>('#relay').element.value).toBe('old (draining)')
    expect(wrapper.get('#relay').attributes('disabled')).toBeUndefined()
  })

  it('hides draining relays that are not assigned', async () => {
    await wrapper.setProps({ orbit: { ...orbit, relay_id: null } })
    expect(
      relaySelect()
        .props('options')
        .map((option) => option.label),
    ).toEqual(['lab', 'eu (managed)'])
  })

  it('saves a changed relay', async () => {
    relaySelect().vm.$emit('update:modelValue', 'eu')
    await submitOrbit()
    expect(updateOrbitMock).toHaveBeenCalledWith(
      ORGANIZATION_ID,
      expect.objectContaining({ id: orbit.id, relay_id: 'eu' }),
    )
  })

  it('clears the relay', async () => {
    await relaySelect().get('button[aria-label="Clear selection"]').trigger('click')
    await submitOrbit()
    expect(updateOrbitMock).toHaveBeenCalledWith(
      ORGANIZATION_ID,
      expect.objectContaining({ id: orbit.id, relay_id: null }),
    )
  })

  it('blocks saving an empty name and resets errors when reopened', async () => {
    await wrapper.get('#name').setValue('')
    await submitOrbit()
    expect(updateOrbitMock).not.toHaveBeenCalled()
    expect(wrapper.get('#name').attributes('aria-invalid')).toBe('true')
    await wrapper.setProps({ visible: false })
    await wrapper.setProps({ visible: true })
    expect(wrapper.get('#name').attributes('aria-invalid')).toBe('false')
    expect(wrapper.get<HTMLInputElement>('#name').element.value).toBe(orbit.name)
  })

  it('loads relays when mounted already open on an empty store', () => {
    wrapper.unmount()
    vi.useFakeTimers({ toFake: ['setTimeout', 'clearTimeout'] })
    vi.clearAllMocks()
    relaysStore.relays = []
    wrapper = mountEditor()
    expect(relaysStore.getRelays).toHaveBeenCalledOnce()
    expect(relaysStore.getRelays).toHaveBeenCalledWith(ORGANIZATION_ID)
  })

  it('loads relays when reopened', async () => {
    await wrapper.setProps({ visible: false })
    vi.clearAllMocks()
    await wrapper.setProps({ visible: true })
    expect(relaysStore.getRelays).toHaveBeenCalledWith(ORGANIZATION_ID)
  })

  it('points to the relays tab when no relay can be used', async () => {
    wrapper.unmount()
    relaysStore.relays = []
    wrapper = mountEditor()
    await flushPromises()
    await relaySelect().get('button[aria-label="Show options"]').trigger('click')
    await flushPromises()
    expect(document.querySelector('a[href="organization-relays"]')?.textContent).toContain(
      'Add a relay',
    )
  })
})
