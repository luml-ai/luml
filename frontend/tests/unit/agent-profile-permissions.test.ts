import { cleanup, fireEvent, render, screen } from '@testing-library/vue'
import { flushPromises } from '@vue/test-utils'
import { createPinia } from 'pinia'
import PrimeVue from 'primevue/config'
import ToastService from 'primevue/toastservice'
import Tooltip from 'primevue/tooltip'
import { afterEach, beforeEach, expect, it, vi } from 'vitest'
import { createMemoryHistory, createRouter } from 'vue-router'
import AgentProfilePage from '@/pages/organization/AgentProfilePage.vue'
import AgentOrbits from '@/components/agents/AgentOrbits.vue'
import { api } from '@/lib/api'
import { PermissionEnum } from '@/lib/api/api.interfaces'
import { OrganizationRoleEnum } from '@/components/organizations/organization.interfaces'
import type { AgentPermission, OrganizationAgent } from '@/lib/api/agents/interfaces'
import { sceneData } from '@/stories/organization/fixtures'
import { allAgentPermissions, lumen, orbie } from '@/stories/agents/fixtures'
import { useOrganizationStore } from '@/stores/organization'

const { organization } = sceneData({})
const member = {
  ...organization,
  role: OrganizationRoleEnum.member,
  permissions: { ...organization.permissions, agent: [PermissionEnum.list, PermissionEnum.read] },
}
const agent: OrganizationAgent = {
  ...orbie,
  organization_id: organization.id,
  client_update: { version: '2.0', status: 'available', reason: null },
  capabilities: { update: { version: 1 } },
}
const orbitAgent: OrganizationAgent = {
  ...lumen,
  organization_id: organization.id,
  level: 'orbit',
  owner_id: 'churn',
  owner_name: 'Churn prediction',
}
const churn = { id: 'churn', name: 'Churn prediction', added_at: '2026-11-02T12:00:00Z' }

// own_skills and own_secrets are rights inside the Skills and Secrets tabs; agent-skills.test.ts
// and agent-secrets.test.ts cover them.
const controls: Record<
  Exclude<AgentPermission, 'orbits' | 'own_skills' | 'own_secrets'>,
  () => HTMLElement | null
> = {
  edit: () => screen.queryByRole('button', { name: 'Edit agent' }),
  pair: () => screen.queryByRole('button', { name: 'Re-pair' }),
  update_client: () => screen.queryByRole('button', { name: 'Update to v2.0' }),
  retire: () => screen.queryByRole('button', { name: 'Retire agent' }),
  delete: () => screen.queryByRole('button', { name: 'Delete agent' }),
  role: () => screen.queryByRole('tab', { name: 'Role' }),
  memory: () => screen.queryByRole('tab', { name: 'Memory' }),
}

beforeEach(() => {
  vi.stubGlobal(
    'ResizeObserver',
    class {
      observe() {}
      unobserve() {}
      disconnect() {}
    },
  )
  vi.stubGlobal('matchMedia', () => ({
    matches: false,
    addEventListener: vi.fn(),
    removeEventListener: vi.fn(),
  }))
  vi.spyOn(api, 'getOrganizations').mockResolvedValue([member])
  vi.spyOn(api.agents, 'listOrbits').mockResolvedValue([churn])
})

afterEach(() => {
  cleanup()
  vi.restoreAllMocks()
  vi.unstubAllGlobals()
})

async function renderProfile(current: OrganizationAgent) {
  vi.spyOn(api.agents, 'get').mockResolvedValue(current)
  const pinia = createPinia()
  const store = useOrganizationStore(pinia)
  store.availableOrganizations = [member]
  store.setCurrentOrganizationId(organization.id)
  const router = createRouter({
    history: createMemoryHistory(),
    routes: [{ path: '/:pathMatch(.*)*', component: { render: () => null } }],
  })
  render(AgentProfilePage, {
    props: { organizationId: organization.id, agentId: current.id },
    global: {
      plugins: [pinia, router, [PrimeVue, { unstyled: true }], ToastService],
      directives: { tooltip: Tooltip },
      stubs: { UiPageLoader: true, UiId: true },
    },
  })
  await flushPromises()
}

it.each(Object.keys(controls) as (keyof typeof controls)[])(
  'shows only the control of the %s permission',
  async (permission) => {
    await renderProfile({ ...agent, permissions: [permission] })
    for (const [name, control] of Object.entries(controls))
      expect(!!control(), name).toBe(name === permission)
    expect(screen.getByRole('tab', { name: 'Orbits' })).toBeTruthy()
    expect(!!screen.queryByRole('heading', { name: 'Danger zone' })).toBe(
      permission === 'retire' || permission === 'delete',
    )
  },
)

it('gives a member without any permission the read-only Overview', async () => {
  await renderProfile({ ...agent, permissions: [] })
  expect(screen.getAllByRole('tab').map((tab) => tab.textContent?.trim())).toEqual(['Overview'])
  for (const control of Object.values(controls)) expect(control()).toBeNull()
  expect(screen.queryByRole('heading', { name: 'Danger zone' })).toBeNull()
  expect(screen.queryByRole('button', { name: 'Continue pairing' })).toBeNull()
})

it('shows the Level row right after Status for every agent', async () => {
  await renderProfile({ ...orbitAgent, permissions: [] })
  const terms = screen.getAllByRole('term').map((term) => term.textContent)
  expect(terms.slice(0, 2)).toEqual(['Status', 'Level'])
  expect(screen.getAllByRole('definition')[1]!.textContent?.replace(/\s+/g, ' ').trim()).toBe(
    'Orbit Churn prediction',
  )
})

it('lets an admin of the agent orbit re-pair it and use Role and Memory only', async () => {
  await renderProfile({
    ...orbitAgent,
    client_version: '1.4.2',
    client_update: agent.client_update,
    capabilities: agent.capabilities,
    permissions: ['role', 'memory', 'pair'],
  })
  expect(controls.pair()).toBeTruthy()
  expect(controls.role()).toBeTruthy()
  expect(controls.memory()).toBeTruthy()
  for (const name of ['edit', 'update_client', 'retire', 'delete'] as const)
    expect(controls[name]()).toBeNull()
  expect(screen.getByText('v1.4.2')).toBeTruthy()
  expect(screen.queryByRole('heading', { name: 'Danger zone' })).toBeNull()
})

it('shows the user of a personal agent its orbits without Add to orbit or Remove', async () => {
  await renderProfile({
    ...agent,
    level: 'personal',
    owner_id: 'priya',
    owner_name: 'Priya Nair',
    permissions: allAgentPermissions.filter((permission) => permission !== 'orbits'),
  })
  await fireEvent.click(screen.getByRole('tab', { name: 'Orbits' }))
  await flushPromises()
  expect(screen.getByRole('row', { name: /Churn prediction/ })).toBeTruthy()
  expect(screen.queryByRole('button', { name: 'Add to orbit' })).toBeNull()
  expect(screen.queryByRole('button', { name: 'Remove from orbit' })).toBeNull()
})

it.each<{ permissions: AgentPermission[] }>([
  { permissions: allAgentPermissions },
  { permissions: ['role', 'memory', 'pair'] },
])(
  'lists the one orbit of an orbit-level agent with nothing to add or remove ($permissions)',
  async ({ permissions }) => {
    render(AgentOrbits, {
      props: {
        agent: { ...orbitAgent, permissions },
        manageableOrbits: [churn, { id: 'fraud', name: 'Fraud detection' }],
        organizationAdmin: true,
      },
      global: {
        plugins: [[PrimeVue, { unstyled: true }]],
        stubs: { UiPageLoader: true, RouterLink: true },
      },
    })
    expect(await screen.findByRole('heading', { name: 'Orbits (1)' })).toBeTruthy()
    expect(
      screen.getByText('Lumen belongs to this orbit and cannot be added to others.'),
    ).toBeTruthy()
    expect(screen.getByRole('row', { name: /Churn prediction/ })).toBeTruthy()
    expect(screen.queryByRole('button')).toBeNull()
  },
)

it('puts the Secrets tab after Orbits for whoever manages the agent', async () => {
  await renderProfile({ ...agent, permissions: ['role', 'memory', 'pair'] })
  expect(screen.getAllByRole('tab').map((tab) => tab.textContent?.trim())).toEqual([
    'Overview',
    'Role',
    'Skills',
    'Memory',
    'Orbits',
    'Secrets',
  ])
})
