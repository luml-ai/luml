import { enableAutoUnmount, flushPromises, mount } from '@vue/test-utils'
import { createPinia } from 'pinia'
import { afterEach, beforeEach, expect, it, vi } from 'vitest'
import { LuiSelect, LuiServices } from '@luml/lui'
import { api } from '@/lib/api'
import { useOrganizationStore } from '@/stores/organization'
import { useOrbitsStore } from '@/stores/orbits'
import OrbitCreator from '@/components/orbits/creator/OrbitCreator.vue'
import OrganizationOrbitSettings from '@/components/organizations/OrganizationOrbitSettings.vue'
import { OrbitRoleEnum } from '@/components/orbits/orbits.interfaces'
import { OrganizationRoleEnum } from '@/components/organizations/organization.interfaces'
import { codie, lumen, notPairedAgent, orbie } from '@/stories/agents/fixtures'
import { sceneData } from '@/stories/organization/fixtures'

const mocks = vi.hoisted(() => ({ confirm: vi.fn(), toast: vi.fn() }))
vi.mock('@luml/lui', async (original) => ({
  ...(await original<typeof import('@luml/lui')>()),
  useConfirm: () => ({ require: mocks.confirm }),
  useToast: () => ({ add: mocks.toast }),
}))
enableAutoUnmount(afterEach)
afterEach(() => vi.restoreAllMocks())

const { details, organization, orbit } = sceneData({})
const existingPerson = details.members[0]!
const existingMember = { ...existingPerson, orbit_id: orbit.id, role: OrbitRoleEnum.admin }
const retired = { ...codie, id: 'retired', status: 'retired' as const }
const duplicate = { ...lumen, name: orbie.name }
const roster = [orbie, duplicate, retired, notPairedAgent]

function setup(orbitAdmin = false) {
  const pinia = createPinia()
  const orgStore = useOrganizationStore(pinia)
  orgStore.availableOrganizations = [
    {
      ...organization,
      role: orbitAdmin ? OrganizationRoleEnum.member : OrganizationRoleEnum.admin,
    },
  ]
  orgStore.setCurrentOrganizationId(organization.id)
  orgStore.organizationDetails = orbitAdmin ? null : details
  const store = useOrbitsStore(pinia)
  vi.spyOn(store, 'getOrbitDetails').mockResolvedValue({
    ...orbit,
    members: [existingMember],
    agents: [orbie],
  })
  vi.spyOn(store, 'refreshMemberCount').mockResolvedValue(undefined)
  const global = {
    plugins: [pinia, LuiServices],
    directives: { tooltip: () => undefined },
    stubs: {
      LuiDialog: {
        props: ['visible'],
        template: '<div v-if="visible"><slot/><slot name="footer"/></div>',
      },
      LuiSelect: {
        props: ['modelValue', 'options', 'multiple', 'id'],
        template: '<select :id="id" />',
      },
      RouterLink: true,
    },
  }
  return { store, orgStore, global }
}

beforeEach(() => {
  vi.spyOn(api.agents, 'list').mockResolvedValue(roster)
  vi.spyOn(api.agents, 'addToOrbit').mockResolvedValue(undefined)
  vi.spyOn(api.agents, 'removeFromOrbit').mockResolvedValue(undefined)
  vi.spyOn(api.bucketSecrets, 'getBucketSecretsList').mockResolvedValue([])
  vi.spyOn(api.relays, 'getRelays').mockResolvedValue([])
})

it('allows orbit admins to select a paired agent by identity with no organization details', async () => {
  const { global, store } = setup(true)
  const wrapper = mount(OrganizationOrbitSettings, {
    props: { visible: true, orbitId: orbit.id },
    global,
  })
  await flushPromises()
  const picker = wrapper.getComponent(LuiSelect)
  expect(picker.props('options').map((option) => option.value)).toEqual([duplicate.id])
  picker.vm.$emit('update:modelValue', [duplicate.id])
  await flushPromises()
  await wrapper.get('.add-button').trigger('click')
  await flushPromises()
  expect(api.agents.addToOrbit).toHaveBeenCalledWith(organization.id, duplicate.id, orbit.id)
  expect(store.refreshMemberCount).toHaveBeenCalledWith(organization.id, orbit.id)
  expect(wrapper.findAll('.agent-row')).toHaveLength(2)
  expect(
    wrapper.findAllComponents(LuiSelect).filter((select) => select.props('multiple') == null),
  ).toHaveLength(1)
  expect(picker.props('modelValue')).toEqual([])
})

it.each([
  [true, 'Search agents in organization', 'add selected agents immediately'],
  [false, 'Search users and agents in organization', 'add selected users and agents immediately'],
])(
  'offers people in the search only to organization admins (orbit admin: %s)',
  async (orbitAdmin, placeholder, intro) => {
    const { global } = setup(orbitAdmin)
    const wrapper = mount(OrganizationOrbitSettings, {
      props: { visible: true, orbitId: orbit.id },
      global,
    })
    await flushPromises()
    expect(wrapper.getComponent(LuiSelect).attributes('placeholder')).toBe(placeholder)
    expect(wrapper.get('.text').text().replace(/\s+/g, ' ')).toContain(intro)
  },
)

it('renders people without a display name and finds agents alongside them', async () => {
  const { orgStore, store, global } = setup()
  const member = structuredClone(existingMember)
  Object.assign(member.user, { full_name: null })
  const candidate = structuredClone(details.members[1]!)
  Object.assign(candidate.user, { full_name: null })
  orgStore.organizationDetails = { ...details, members: [candidate] }
  vi.mocked(store.getOrbitDetails).mockResolvedValue({ ...orbit, members: [member], agents: [] })
  const wrapper = mount(OrganizationOrbitSettings, {
    props: { visible: true, orbitId: orbit.id },
    global,
  })
  await flushPromises()
  expect(wrapper.get('h4').text()).toBe(member.user.email)
  const picker = wrapper.getComponent(LuiSelect)
  expect(
    picker
      .props('options')
      .filter((option) => option.label.toLowerCase().includes('orbie'))
      .map((option) => option.value),
  ).toEqual([orbie.id, duplicate.id])
})

it('retains failed agents for retry while preserving successful people and unsaved role changes', async () => {
  const { store, global } = setup()
  const newPerson = details.members[1]!
  const addPerson = vi.spyOn(store, 'addMemberToOrbit').mockResolvedValue({
    ...newPerson,
    orbit_id: orbit.id,
    role: OrbitRoleEnum.member,
  })
  vi.mocked(api.agents.addToOrbit).mockRejectedValueOnce(new Error('Unavailable'))
  const wrapper = mount(OrganizationOrbitSettings, {
    props: { visible: true, orbitId: orbit.id },
    global,
  })
  await flushPromises()
  wrapper.get('.table').getComponent(LuiSelect).vm.$emit('update:modelValue', OrbitRoleEnum.member)
  const picker = wrapper.getComponent(LuiSelect)
  picker.vm.$emit('update:modelValue', [newPerson.user.id, duplicate.id])
  await flushPromises()
  await wrapper.get('.add-button').trigger('click')
  await flushPromises()
  expect(picker.props('modelValue')).toEqual([duplicate.id])
  expect(wrapper.get('.footer-buttons button').attributes('disabled')).toBeUndefined()
  await wrapper.get('.add-button').trigger('click')
  await flushPromises()
  expect(addPerson).toHaveBeenCalledOnce()
  expect(wrapper.findAll('.agent-row')).toHaveLength(2)
})

it('confirms removal by name, keeps the agent on failure and removes it after a successful retry', async () => {
  const { global, store } = setup()
  const wrapper = mount(OrganizationOrbitSettings, {
    props: { visible: true, orbitId: orbit.id },
    global,
  })
  await flushPromises()
  await wrapper.get('[aria-label="Remove Orbie from orbit"]').trigger('click')
  const confirmation = mocks.confirm.mock.lastCall![0]
  expect(confirmation.header).toBe('Remove Orbie from Churn prediction?')
  expect(confirmation.message).toBe('Orbie can no longer be assigned tasks in Churn prediction.')
  expect(api.agents.removeFromOrbit).not.toHaveBeenCalled()
  vi.mocked(api.agents.removeFromOrbit).mockRejectedValueOnce(new Error('Unavailable'))
  await confirmation.accept()
  expect(wrapper.find('.agent-row').exists()).toBe(true)
  expect(store.refreshMemberCount).not.toHaveBeenCalled()
  await confirmation.accept()
  expect(api.agents.removeFromOrbit).toHaveBeenCalledWith(organization.id, orbie.id, orbit.id)
  expect(store.refreshMemberCount).toHaveBeenCalledOnce()
  expect(wrapper.find('.agent-row').exists()).toBe(false)
})

it('creates an orbit with selected agent IDs and human roles, dropping deselected agents', async () => {
  const { global, store } = setup()
  const create = vi
    .spyOn(store, 'createOrbit')
    .mockRejectedValueOnce(new Error('Unavailable'))
    .mockResolvedValue(orbit)
  const wrapper = mount(OrbitCreator, {
    props: { visible: false, organizationId: organization.id },
    global,
  })
  await wrapper.setProps({ visible: true })
  await flushPromises()
  const picker = wrapper.getComponent(LuiSelect)
  expect(picker.props('options')).toContainEqual(expect.objectContaining({ value: duplicate.id }))
  expect(picker.props('options')).not.toContainEqual(expect.objectContaining({ value: retired.id }))
  expect(picker.props('options')).not.toContainEqual(
    expect.objectContaining({ value: notPairedAgent.id }),
  )
  picker.vm.$emit('update:modelValue', [existingPerson.user.id, duplicate.id, orbie.id])
  await flushPromises()
  expect(wrapper.findAll('.agent-role')).toHaveLength(2)
  expect(wrapper.findAll('.members select')).toHaveLength(1)
  wrapper.get('.members').getComponent(LuiSelect).vm.$emit('update:modelValue', OrbitRoleEnum.admin)
  picker.vm.$emit('update:modelValue', [existingPerson.user.id, duplicate.id])
  await flushPromises()
  await wrapper.get('#name').setValue('New orbit')
  wrapper
    .findAllComponents(LuiSelect)
    .find((select) => select.attributes('id') === 'bucket')!
    .vm.$emit('update:modelValue', 'bucket')
  const form = wrapper.get('form')
  await form.trigger('submit')
  await vi.waitFor(() => expect(create).toHaveBeenCalledOnce())
  expect(picker.props('modelValue')).toEqual([existingPerson.user.id, duplicate.id])
  await form.trigger('submit')
  await vi.waitFor(() => expect(create).toHaveBeenCalledTimes(2))
  expect(create).toHaveBeenLastCalledWith(
    organization.id,
    expect.objectContaining({
      members: [{ user_id: existingPerson.user.id, role: OrbitRoleEnum.admin }],
      agent_ids: [duplicate.id],
    }),
  )
  expect(wrapper.emitted('created')).toEqual([[orbit]])
  await wrapper.setProps({ visible: false })
  await wrapper.setProps({ visible: true })
  expect(wrapper.getComponent(LuiSelect).props('modelValue')).toEqual([])
})

it('discards selections and pending agent options when New Orbit switches organizations', async () => {
  const { global } = setup()
  let finish!: (value: typeof roster) => void
  vi.mocked(api.agents.list)
    .mockReturnValueOnce(
      new Promise((resolve) => {
        finish = resolve
      }),
    )
    .mockResolvedValueOnce([codie])
  const wrapper = mount(OrbitCreator, {
    props: { visible: true, organizationId: organization.id },
    global,
  })
  wrapper.getComponent(LuiSelect).vm.$emit('update:modelValue', [existingPerson.user.id])
  await wrapper.setProps({ organizationId: 'other' })
  finish(roster)
  await flushPromises()
  const picker = wrapper.getComponent(LuiSelect)
  expect(picker.props('options').map((option) => option.value)).toEqual([codie.id])
  expect(picker.props('modelValue')).toEqual([])
})

it('keeps a pending creation in its original organization if the user switches away', async () => {
  const { global, store, orgStore } = setup()
  let finish!: (value: typeof orbit) => void
  vi.spyOn(api, 'createOrbit').mockReturnValueOnce(new Promise((resolve) => (finish = resolve)))
  const wrapper = mount(OrbitCreator, {
    props: { visible: true, organizationId: organization.id },
    global,
  })
  wrapper.getComponent(LuiSelect).vm.$emit('update:modelValue', [duplicate.id])
  await flushPromises()
  await wrapper.get('#name').setValue('New orbit')
  wrapper
    .findAllComponents(LuiSelect)
    .find((select) => select.attributes('id') === 'bucket')!
    .vm.$emit('update:modelValue', 'bucket')
  await wrapper.get('form').trigger('submit')
  await vi.waitFor(() => expect(api.createOrbit).toHaveBeenCalledOnce())
  orgStore.availableOrganizations.push({ ...organization, id: 'other' })
  orgStore.setCurrentOrganizationId('other')
  orgStore.organizationDetails = { ...details, id: 'other', orbits: [] }
  await wrapper.setProps({ organizationId: 'other' })
  finish(orbit)
  await flushPromises()
  expect(store.orbitsList).toEqual([])
  expect(orgStore.organizationDetails.orbits).toEqual([])
  expect(wrapper.emitted('created')).toBeUndefined()
  expect(wrapper.emitted('update:visible')).toBeUndefined()
})

it('offers no orbit-level agent of another orbit and lists the own one without Remove', async () => {
  const { global, store } = setup(true)
  const own = { ...lumen, level: 'orbit' as const, owner_id: orbit.id, owner_name: orbit.name }
  const foreign = { ...codie, level: 'orbit' as const, owner_id: 'fraud', owner_name: 'Fraud' }
  vi.mocked(api.agents.list).mockResolvedValue([orbie, own, foreign])
  vi.mocked(store.getOrbitDetails).mockResolvedValue({
    ...orbit,
    members: [existingMember],
    agents: [own],
  })
  const wrapper = mount(OrganizationOrbitSettings, {
    props: { visible: true, orbitId: orbit.id },
    global,
  })
  await flushPromises()
  const picker = wrapper.getComponent(LuiSelect)
  expect(picker.props('options').map((option) => option.value)).toEqual([orbie.id])
  expect(wrapper.findAll('.agent-row')).toHaveLength(1)
  expect(wrapper.get('.agent-row').text()).toContain(own.name)
  expect(wrapper.find(`[aria-label="Remove ${own.name} from orbit"]`).exists()).toBe(false)
})

it('offers no orbit-level agent in New Orbit', async () => {
  const { global } = setup()
  const orbitLevel = { ...codie, level: 'orbit' as const, owner_id: orbit.id, owner_name: 'X' }
  vi.mocked(api.agents.list).mockResolvedValue([orbie, orbitLevel])
  const wrapper = mount(OrbitCreator, {
    props: { visible: true, organizationId: organization.id },
    global,
  })
  await flushPromises()
  expect(wrapper.getComponent(LuiSelect).props('options')).toContainEqual(
    expect.objectContaining({ value: orbie.id }),
  )
  expect(wrapper.getComponent(LuiSelect).props('options')).not.toContainEqual(
    expect.objectContaining({ value: orbitLevel.id }),
  )
})
