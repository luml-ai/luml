import { cleanup, fireEvent, render, screen, within } from '@testing-library/vue'
import { flushPromises } from '@vue/test-utils'
import { createPinia } from 'pinia'
import PrimeVue from 'primevue/config'
import ToastService from 'primevue/toastservice'
import Tooltip from 'primevue/tooltip'
import { afterEach, beforeEach, expect, it, vi } from 'vitest'
import { defineComponent, h, type Component } from 'vue'
import { createMemoryHistory, createRouter } from 'vue-router'
import AgentProfilePage from '@/pages/organization/AgentProfilePage.vue'
import { outletRegistryKey } from '@/extensions'
import { api } from '@/lib/api'
import { PermissionEnum } from '@/lib/api/api.interfaces'
import { OrganizationRoleEnum } from '@/components/organizations/organization.interfaces'
import type { OrganizationAgent } from '@/lib/api/agents/interfaces'
import { sceneData } from '@/stories/organization/fixtures'
import { orbie } from '@/stories/agents/fixtures'
import { useOrganizationStore } from '@/stores/organization'

const { organization } = sceneData({})
const agent = { ...orbie, organization_id: organization.id }
const updatableAgent: OrganizationAgent = {
  ...agent,
  client_update: { version: '2.0', status: 'available', reason: null },
  capabilities: { update: { version: 1 } },
}
const overviewExtension = defineComponent(
  (props: { agent: OrganizationAgent; readOnly: boolean }) => () =>
    h('p', `${props.agent.name}: ${props.readOnly ? 'read-only' : 'active'}`),
  { props: ['agent', 'readOnly'] },
)

beforeEach(() => {
  vi.stubGlobal(
    'ResizeObserver',
    class {
      observe() {}
      unobserve() {}
      disconnect() {}
    },
  )
  vi.spyOn(api, 'getOrganizations').mockResolvedValue([organization])
})

afterEach(() => {
  cleanup()
  vi.restoreAllMocks()
  vi.unstubAllGlobals()
  vi.useRealTimers()
})

function renderProfile(outlets: [string, Component[]][] = []) {
  const pinia = createPinia()
  const store = useOrganizationStore(pinia)
  store.availableOrganizations = [organization]
  store.setCurrentOrganizationId(organization.id)
  const router = createRouter({
    history: createMemoryHistory(),
    routes: [{ path: '/:pathMatch(.*)*', component: { render: () => null } }],
  })
  return render(AgentProfilePage, {
    props: { organizationId: organization.id, agentId: agent.id },
    global: {
      plugins: [pinia, router, [PrimeVue, { unstyled: true }], ToastService],
      directives: { tooltip: Tooltip },
      stubs: {
        UiPageLoader: true,
        UiId: true,
      },
      provide: {
        [outletRegistryKey as symbol]: new Map<string, Component[]>([
          ['agent-profile-setup-rows', [() => [h('dt', 'Package setup'), h('dd', 'Installed')]]],
          ['agent-profile-overview', [overviewExtension]],
          ...outlets,
        ]),
      },
    },
  })
}

it('renders package contributions inside Setup and below it with the current agent', async () => {
  vi.spyOn(api.agents, 'get').mockResolvedValue({ ...agent, status: 'retired' })
  renderProfile()
  const row = await screen.findByText('Package setup')
  const details = row.closest('dl')
  if (!details) throw new Error('Package setup must be inside the Setup details')
  expect(within(details).getByText('Installed')).toBeTruthy()
  const extension = screen.getByText(`${agent.name}: read-only`)
  expect(details.compareDocumentPosition(extension) & Node.DOCUMENT_POSITION_FOLLOWING).toBeTruthy()
  expect(details.contains(extension)).toBe(false)
})

it('lets a package replace the Harness value and shows the harness without one', async () => {
  vi.spyOn(api.agents, 'get').mockResolvedValue({ ...agent, harness: 'claude' })
  renderProfile()
  const label = await screen.findByText('Harness')
  expect(label.nextElementSibling?.textContent?.trim()).toBe('claude')
  cleanup()
  const harnessExtension = defineComponent(
    (props: { agent: OrganizationAgent; readOnly: boolean }) => () =>
      h(
        'span',
        `${props.agent.harness} from the package, ${props.readOnly ? 'read-only' : 'active'}`,
      ),
    { props: ['agent', 'readOnly'] },
  )
  renderProfile([['agent-profile-harness', [harnessExtension]]])
  const row = await screen.findByText('Harness')
  expect(row.nextElementSibling?.textContent).toBe('claude from the package, active')
})

it('ignores a previous profile request that finishes after navigation', async () => {
  let finish!: (value: OrganizationAgent) => void
  const pending = new Promise<OrganizationAgent>((resolve) => {
    finish = resolve
  })
  const get = vi.spyOn(api.agents, 'get').mockReturnValueOnce(pending)
  const next = { ...agent, id: 'another-id', name: 'Another agent' }
  get.mockResolvedValueOnce(next)
  const profile = renderProfile()
  await flushPromises()
  await profile.rerender({ agentId: next.id })
  await screen.findByRole('heading', { name: next.name })
  finish(agent)
  await flushPromises()
  expect(screen.queryByRole('heading', { name: agent.name })).toBeNull()
  expect(get).toHaveBeenLastCalledWith(organization.id, next.id)
})

it('clears the profile if membership is revoked during a refresh', async () => {
  vi.useFakeTimers()
  vi.spyOn(api.agents, 'get')
    .mockResolvedValueOnce(agent)
    .mockRejectedValueOnce({
      isAxiosError: true,
      response: { status: 403, data: { detail: 'Access denied' } },
    })
  renderProfile()
  await flushPromises()
  expect(screen.getByRole('heading', { name: agent.name })).toBeTruthy()
  await vi.advanceTimersByTimeAsync(10_000)
  expect(screen.getByRole('alert').textContent).toBe('Access denied')
  expect(screen.queryByRole('heading', { name: agent.name })).toBeNull()
})

it('shows the wait after a refused refresh and asks nothing until Retry-After has passed', async () => {
  vi.useFakeTimers()
  const get = vi
    .spyOn(api.agents, 'get')
    .mockResolvedValueOnce(agent)
    .mockRejectedValueOnce({
      isAxiosError: true,
      message: 'Request failed with status code 429',
      response: {
        status: 429,
        headers: { 'retry-after': '30' },
        data: { detail: 'Too many requests' },
      },
    })
    .mockResolvedValue(agent)
  renderProfile()
  await flushPromises()
  await vi.advanceTimersByTimeAsync(10_000)
  expect(screen.getByRole('alert').textContent).toBe('Too many requests. Try again in 30 seconds.')
  expect(screen.getByRole('heading', { name: agent.name })).toBeTruthy()
  expect(get).toHaveBeenCalledTimes(2)
  expect(api.getOrganizations).toHaveBeenCalledTimes(2)

  await vi.advanceTimersByTimeAsync(29_999)
  expect(get).toHaveBeenCalledTimes(2)
  expect(api.getOrganizations).toHaveBeenCalledTimes(2)

  await vi.advanceTimersByTimeAsync(1)
  expect(get).toHaveBeenCalledTimes(3)
  expect(screen.queryByRole('alert')).toBeNull()
})

it('shows a read-only Overview after an admin is demoted while viewing the profile', async () => {
  vi.useFakeTimers()
  vi.mocked(api.getOrganizations).mockResolvedValue([
    { ...organization, role: OrganizationRoleEnum.admin },
  ])
  vi.spyOn(api.agents, 'get')
    .mockResolvedValueOnce(updatableAgent)
    .mockResolvedValue({ ...updatableAgent, permissions: [] })
  renderProfile()
  await flushPromises()
  const actions = ['Edit agent', 'Re-pair', 'Retire agent', 'Delete agent', 'Update to v2.0']
  for (const name of actions) expect(screen.getByRole('button', { name })).toBeTruthy()
  await fireEvent.click(screen.getByRole('button', { name: 'Update to v2.0' }))
  expect(screen.getByRole('dialog')).toBeTruthy()

  vi.mocked(api.getOrganizations).mockResolvedValue([
    {
      ...organization,
      role: OrganizationRoleEnum.member,
      permissions: {
        ...organization.permissions,
        agent: [PermissionEnum.list, PermissionEnum.read],
      },
    },
  ])
  await vi.advanceTimersByTimeAsync(10_000)
  expect(screen.getByRole('heading', { name: agent.name })).toBeTruthy()
  expect(screen.getByText(`${agent.name}: read-only`)).toBeTruthy()
  expect(screen.queryByRole('tab', { name: 'Orbits' })).toBeNull()
  expect(screen.queryByRole('dialog')).toBeNull()
  for (const name of actions) expect(screen.queryByRole('button', { name })).toBeNull()
})

it('shows update progress on the read-only Overview', async () => {
  vi.mocked(api.getOrganizations).mockResolvedValue([
    {
      ...organization,
      role: OrganizationRoleEnum.member,
      permissions: { ...organization.permissions, agent: [PermissionEnum.read] },
    },
  ])
  vi.spyOn(api.agents, 'get').mockResolvedValue({
    ...updatableAgent,
    client_update: { version: '2.0', status: 'updating', reason: null },
  })
  renderProfile()
  const progress = await screen.findByRole<HTMLButtonElement>('button', {
    name: 'Updating to v2.0',
  })
  expect(progress.disabled).toBe(true)
  expect(screen.queryByRole('button', { name: /Retry update|^Update to/ })).toBeNull()
})

it('allows confirmation only while online with the update capability and the same release', async () => {
  vi.useFakeTimers()
  vi.spyOn(api.agents, 'get')
    .mockResolvedValueOnce({ ...updatableAgent, status: 'offline' })
    .mockResolvedValueOnce(updatableAgent)
    .mockResolvedValueOnce({
      ...updatableAgent,
      client_update: { version: '3.0', status: 'available', reason: null },
    })
    .mockResolvedValueOnce({ ...updatableAgent, capabilities: {} })
    .mockResolvedValueOnce({ ...updatableAgent, status: 'retired' })
  renderProfile()
  await flushPromises()
  expect(screen.getByRole<HTMLButtonElement>('button', { name: 'Update to v2.0' }).disabled).toBe(
    true,
  )
  await vi.advanceTimersByTimeAsync(10_000)
  await fireEvent.click(screen.getByRole('button', { name: 'Update to v2.0' }))
  expect(screen.getByRole('dialog', { name: 'Update the Prisma client to v2.0?' })).toBeTruthy()
  await vi.advanceTimersByTimeAsync(10_000)
  expect(screen.queryByRole('dialog')).toBeNull()
  await fireEvent.click(screen.getByRole('button', { name: 'Update to v3.0' }))
  await vi.advanceTimersByTimeAsync(10_000)
  expect(screen.queryByRole('dialog')).toBeNull()
  expect(screen.queryByRole('button', { name: /Update to/ })).toBeNull()
  await vi.advanceTimersByTimeAsync(10_000)
  expect(screen.getByText('Retired')).toBeTruthy()
  expect(screen.queryByRole('button', { name: /Update to/ })).toBeNull()
})

it('closes the orbit confirmation and reloads memberships when the agent retires', async () => {
  vi.useFakeTimers()
  vi.spyOn(api.agents, 'get')
    .mockResolvedValueOnce(agent)
    .mockResolvedValue({ ...agent, status: 'retired' })
  vi.spyOn(api.agents, 'listOrbits')
    .mockResolvedValueOnce([{ id: 'churn', name: 'Churn prediction', added_at: agent.created_at }])
    .mockResolvedValue([])
  renderProfile()
  await flushPromises()
  await fireEvent.click(screen.getByRole('tab', { name: 'Orbits' }))
  await flushPromises()
  await fireEvent.click(screen.getByRole('button', { name: 'Remove from orbit' }))
  expect(screen.getByRole('dialog')).toBeTruthy()
  await vi.advanceTimersByTimeAsync(10_000)
  expect(screen.queryByRole('dialog')).toBeNull()
  expect(screen.queryByRole('button', { name: 'Add to orbit' })).toBeNull()
  expect(screen.getByText('Not in any orbit.')).toBeTruthy()
})

function setupTerms(): string[] {
  const details = screen.getByText('Status').closest('dl')
  if (!details) throw new Error('No Setup details')
  return [...details.querySelectorAll('dt')].map((term) => term.textContent?.trim() ?? '')
}

it('shows the public setup rows without capabilities and re-pairs from the Pairing row', async () => {
  vi.spyOn(api.agents, 'get').mockResolvedValue({
    ...agent,
    llm: 'sonnet',
    capabilities: { sessions: { version: 1 } },
  })
  renderProfile()
  await screen.findByText('Package setup')
  expect(setupTerms()).toEqual([
    'Status',
    'Level',
    'Pairing',
    'Harness',
    'LLM',
    'Package setup',
    'Prisma client',
  ])
  expect(screen.getByText('LLM').nextElementSibling?.textContent).toBe('sonnet')
  expect(screen.queryByText(/sessions \(v1\)/)).toBeNull()
  expect(screen.queryByRole('button', { name: 'Agent setup' })).toBeNull()
  await fireEvent.click(screen.getByRole('button', { name: 'Re-pair' }))
  expect(screen.getByRole('dialog')).toBeTruthy()
})

it('lets a package replace the LLM and client rows and take over re-pairing', async () => {
  vi.spyOn(api.agents, 'get').mockResolvedValue(agent)
  const row = (label: string) =>
    defineComponent(() => () => [h('dt', label), h('dd', `${label} from the package`)])
  const setupActions = defineComponent(
    (props: { agent: OrganizationAgent; readOnly: boolean; rePair?: () => void }) => () =>
      h('button', { disabled: props.readOnly, onClick: props.rePair }, 'Agent setup'),
    { props: ['agent', 'readOnly', 'rePair'] },
  )
  renderProfile([
    ['agent-profile-llm', [row('Model')]],
    ['agent-profile-client', [row('Client')]],
    ['agent-profile-setup-actions', [setupActions]],
  ])
  await screen.findByText('Package setup')
  expect(setupTerms()).toEqual([
    'Status',
    'Level',
    'Pairing',
    'Harness',
    'Model',
    'Package setup',
    'Client',
  ])
  const heading = screen.getByRole('heading', { name: 'Setup' })
  const gear = screen.getByRole('button', { name: 'Agent setup' })
  expect(heading.parentElement?.contains(gear)).toBe(true)
  expect(screen.queryByRole('button', { name: 'Re-pair' })).toBeNull()
  expect(screen.queryByRole('button', { name: 'Continue pairing' })).toBeNull()
  await fireEvent.click(gear)
  expect(screen.getByRole('dialog')).toBeTruthy()
  expect(screen.getByRole('button', { name: 'Re-pair' })).toBeTruthy()
})
