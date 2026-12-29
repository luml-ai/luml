import { LuiServices } from '@luml/lui'
import { enableAutoUnmount, flushPromises, mount, RouterLinkStub } from '@vue/test-utils'
import { afterEach, describe, expect, it, vi } from 'vitest'
import AgentLevel from '@/components/agents/AgentLevel.vue'
import AddAgentDialog from '@/components/organizations/AddAgentDialog.vue'
import OrganizationAgentsTable from '@/components/organizations/OrganizationAgentsTable.vue'
import { api } from '@/lib/api'
import type { OrganizationAgent } from '@/lib/api/agents/interfaces'
import type { BucketSecret } from '@/lib/api/bucket-secrets/interfaces'
import { codie, lumen, orbie } from '@/stories/agents/fixtures'

enableAutoUnmount(afterEach)
afterEach(() => vi.restoreAllMocks())

const orbitAgent: OrganizationAgent = {
  ...lumen,
  level: 'orbit',
  owner_id: 'churn',
  owner_name: 'Churn prediction',
}
const personalAgent: OrganizationAgent = {
  ...codie,
  level: 'personal',
  owner_id: 'priya',
  owner_name: 'Priya Nair',
}
const bucket = { id: 'eu', bucket_name: 'luml-artifacts-eu' } as BucketSecret
const orbits = [
  { id: 'churn', name: 'Churn prediction' },
  { id: 'fraud', name: 'Fraud detection' },
]
const users = [{ id: 'priya', name: 'Priya Nair' }]
const SelectStub = {
  name: 'LuiSelect',
  props: ['modelValue', 'options', 'id'],
  emits: ['update:modelValue'],
  template: '<select :id="id" />',
}

function levelText(agent: Pick<OrganizationAgent, 'level' | 'owner_name'>) {
  const wrapper = mount(AgentLevel, { props: { agent } })
  return { text: wrapper.text(), owner: wrapper.find('.owner') }
}

describe('AgentLevel', () => {
  it('names the level and, in muted text, the orbit or the user it belongs to', () => {
    expect(levelText(orbie).text).toBe('Organization')
    expect(levelText(orbie).owner.exists()).toBe(false)
    const orbit = levelText(orbitAgent)
    expect(orbit.text.replace(/\s+/g, ' ')).toBe('Orbit Churn prediction')
    expect(orbit.owner.text()).toBe('Churn prediction')
    expect(levelText(personalAgent).owner.text()).toBe('Priya Nair')
  })

  it('shows only the level of a retired agent whose owner is gone', () => {
    const gone = levelText({ level: 'personal', owner_name: null })
    expect(gone.text).toBe('Personal')
    expect(gone.owner.exists()).toBe(false)
  })
})

it('shows a Level column between Agent and Status, also for retired agents', async () => {
  const wrapper = mount(OrganizationAgentsTable, {
    props: {
      agents: [orbie, orbitAgent, { ...personalAgent, status: 'retired', owner_name: null }],
      canPair: true,
      readOnly: false,
    },
    global: {
      plugins: [LuiServices],
      stubs: { RouterLink: RouterLinkStub },
    },
  })
  expect(wrapper.findAll('th').map((cell) => cell.text())).toEqual([
    'Agent',
    'Level',
    'Status',
    'Date added',
    '',
  ])
  const levelCells = () =>
    wrapper.findAll('tbody tr').flatMap((row) => {
      const cells = row.findAll('td')
      return cells.length === 5 ? [cells[1]!.text().replace(/\s+/g, ' ')] : []
    })
  expect(levelCells()).toEqual(['Organization', 'Orbit Churn prediction'])
  await wrapper.get('button[aria-expanded]').trigger('click')
  expect(levelCells()).toEqual(['Organization', 'Orbit Churn prediction', 'Personal'])
})

describe('Add agent', () => {
  function openAdd() {
    return mount(AddAgentDialog, {
      props: { buckets: [bucket], orbits, users, saving: false },
      global: {
        plugins: [LuiServices],
        stubs: { LuiDialog: { template: '<div><slot /></div>' }, LuiSelect: SelectStub },
      },
    })
  }

  async function fill(wrapper: ReturnType<typeof openAdd>, level: string) {
    await wrapper.get('#agent-name').setValue('Shiny 01')
    const levelButton = wrapper.findAll('button').find((button) => button.text() === level)
    await levelButton!.trigger('click')
    const bucketSelect = wrapper
      .findAllComponents(SelectStub)
      .find((select) => select.props('id') === 'agent-bucket')
    bucketSelect!.vm.$emit('update:modelValue', bucket.id)
    await flushPromises()
  }

  function ownerSelect(wrapper: ReturnType<typeof openAdd>, id: string) {
    return wrapper.findAllComponents(SelectStub).find((select) => select.props('id') === id)
  }

  function create(wrapper: ReturnType<typeof openAdd>) {
    return wrapper.findAll('button').find((button) => button.text() === 'Create')!
  }

  it('defaults to the organization level with its hint and sends no owner', async () => {
    const wrapper = openAdd()
    const organization = wrapper.findAll('button').find((b) => b.text() === 'Organization')!
    expect(organization.attributes('aria-pressed')).toBe('true')
    expect(wrapper.text()).toContain(
      'Configured by organization admins. Works in the orbits it is added to.',
    )
    expect(ownerSelect(wrapper, 'agent-orbit')).toBeUndefined()
    expect(ownerSelect(wrapper, 'agent-user')).toBeUndefined()
    await fill(wrapper, 'Organization')
    await wrapper.get('form').trigger('submit')
    expect(wrapper.emitted('create')).toEqual([
      [
        {
          name: 'Shiny 01',
          character: 'lumen',
          color: 'gold',
          bucket_secret_id: bucket.id,
          level: 'organization',
        },
      ],
    ])
  })

  it('requires the orbit of an orbit-level agent before Create', async () => {
    const wrapper = openAdd()
    await fill(wrapper, 'Orbit')
    expect(wrapper.text()).toContain('Belongs to one orbit. Its admins can configure it too.')
    const orbitSelect = ownerSelect(wrapper, 'agent-orbit')!
    expect(orbitSelect.props('options')).toEqual(
      orbits.map(({ id, name }) => ({ value: id, label: name })),
    )
    expect(wrapper.find('label[for="agent-orbit"]').text()).toBe('Orbit *')
    expect(create(wrapper).attributes('disabled')).toBeDefined()
    await wrapper.get('form').trigger('submit')
    expect(wrapper.emitted('create')).toBeUndefined()
    orbitSelect.vm.$emit('update:modelValue', 'fraud')
    await flushPromises()
    expect(create(wrapper).attributes('disabled')).toBeUndefined()
    await wrapper.get('form').trigger('submit')
    expect(wrapper.emitted('create')![0]![0]).toMatchObject({ level: 'orbit', orbit_id: 'fraud' })
    expect(wrapper.emitted('create')![0]![0]).not.toHaveProperty('user_id')
  })

  it('requires the user of a personal agent and drops an orbit chosen before', async () => {
    const wrapper = openAdd()
    await fill(wrapper, 'Orbit')
    ownerSelect(wrapper, 'agent-orbit')!.vm.$emit('update:modelValue', 'churn')
    const personal = wrapper.findAll('button').find((button) => button.text() === 'Personal')!
    await personal.trigger('click')
    expect(wrapper.text()).toContain(
      'Belongs to one user, who configures it and supervises all its tasks.',
    )
    expect(ownerSelect(wrapper, 'agent-orbit')).toBeUndefined()
    const userSelect = ownerSelect(wrapper, 'agent-user')!
    expect(userSelect.props('options')).toEqual(
      users.map(({ id, name }) => ({ value: id, label: name })),
    )
    expect(create(wrapper).attributes('disabled')).toBeDefined()
    userSelect.vm.$emit('update:modelValue', 'priya')
    await flushPromises()
    await wrapper.get('form').trigger('submit')
    const payload = wrapper.emitted('create')![0]![0]
    expect(payload).toMatchObject({ level: 'personal', user_id: 'priya' })
    expect(payload).not.toHaveProperty('orbit_id')
  })

  it('does not show the level in Edit agent', () => {
    vi.spyOn(api.agents, 'getMemory').mockRejectedValue(new Error('Unavailable'))
    const wrapper = mount(AddAgentDialog, {
      props: { agent: orbitAgent, saving: false },
      global: {
        plugins: [LuiServices],
        stubs: { LuiDialog: { template: '<div><slot /></div>' }, LuiSelect: SelectStub },
      },
    })
    expect(wrapper.text()).not.toContain('Level')
    expect(wrapper.findAll('button').some((button) => button.text() === 'Orbit')).toBe(false)
  })
})
