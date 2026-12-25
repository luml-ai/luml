import { cleanup, fireEvent, render, screen, within } from '@testing-library/vue'
import PrimeVue from 'primevue/config'
import ConfirmationService from 'primevue/confirmationservice'
import ConfirmDialog from 'primevue/confirmdialog'
import ToastService from 'primevue/toastservice'
import Tooltip from 'primevue/tooltip'
import { afterEach, beforeEach, expect, it, vi } from 'vitest'
import { defineComponent, h } from 'vue'
import { createMemoryHistory, createRouter } from 'vue-router'
import AgentSecrets from '@/components/agents/AgentSecrets.vue'
import { api } from '@/lib/api'
import type {
  AgentPermission,
  AgentStatusValue,
  OrganizationAgent,
} from '@/lib/api/agents/interfaces'
import type { GivenSecret, OrganizationSecret, OwnSecret } from '@/lib/api/agent-secrets/interfaces'
import { allAgentPermissions, orbie } from '@/stories/agents/fixtures'

const LEAKED = 'leaked-secret-value'
const given: GivenSecret[] = [
  { secret_id: 'github-token', name: 'GITHUB_TOKEN', created_at: '2026-11-03T12:00:00Z' },
  { secret_id: 'warehouse', name: 'WAREHOUSE_READONLY', created_at: '2026-11-05T12:00:00Z' },
]
const own = {
  id: 'wandb',
  name: 'WANDB_API_KEY',
  tags: [],
  created_by: 'Priya Nair',
  created_at: '2026-11-08T12:00:00Z',
  updated_at: '2026-11-08T12:00:00Z',
  value: LEAKED,
} as OwnSecret
const slack: OrganizationSecret = {
  id: 'slack',
  name: 'SLACK_WEBHOOK',
  tags: [],
  agents: [],
  created_at: '2026-11-08T12:00:00Z',
  updated_at: '2026-11-08T12:00:00Z',
}
const declared = { secrets: { version: 1 } }
const orbitAdmin: AgentPermission[] = ['role', 'memory', 'own_skills', 'own_secrets', 'pair']
const withoutOwn = allAgentPermissions.filter(
  (permission) => permission !== 'own_skills' && permission !== 'own_secrets',
)

beforeEach(() => {
  vi.spyOn(api.agentSecrets, 'listGiven').mockResolvedValue(given)
  vi.spyOn(api.agentSecrets, 'listOwn').mockResolvedValue([own])
  vi.stubGlobal('matchMedia', () => ({
    matches: false,
    addEventListener: vi.fn(),
    removeEventListener: vi.fn(),
  }))
})

afterEach(() => {
  cleanup()
  vi.restoreAllMocks()
  vi.unstubAllGlobals()
})

function showSecrets(
  organizationAdmin: boolean,
  agent: Partial<OrganizationAgent> & { status?: AgentStatusValue } = {},
) {
  const router = createRouter({
    history: createMemoryHistory(),
    routes: [
      { path: '/:pathMatch(.*)*', component: { render: () => null } },
      { path: '/s/:id', name: 'organization-secrets', component: { render: () => null } },
    ],
  })
  const host = defineComponent(() => () => [
    h(AgentSecrets, {
      agent: { ...orbie, capabilities: declared, ...agent },
      organizationAdmin,
    }),
    h(ConfirmDialog),
  ])
  return render(host, {
    global: {
      plugins: [router, [PrimeVue, { unstyled: true }], ToastService, ConfirmationService],
      directives: { tooltip: Tooltip },
      stubs: { UiPageLoader: true },
    },
  })
}

const organizationBlock = () => screen.getByRole('table', { name: 'Organization secrets' })
const ownBlock = () => screen.getByRole('table', { name: 'Own secrets' })

async function loaded(): Promise<void> {
  await screen.findByRole('heading', { name: 'Own secrets (1)' })
}

it('lets an organization admin change both blocks of an organization-level agent', async () => {
  showSecrets(true)
  await loaded()
  expect(screen.getByRole('heading', { name: 'Organization secrets (2)' })).toBeTruthy()
  expect(screen.getByRole('button', { name: /Add secret/ })).toBeTruthy()
  expect(within(organizationBlock()).getAllByRole('button', { name: /^Remove / })).toHaveLength(2)
  expect(screen.getByRole('button', { name: /Create secret/ })).toBeTruthy()
  expect(within(ownBlock()).getByRole('button', { name: 'Settings of WANDB_API_KEY' })).toBeTruthy()
  expect(within(ownBlock()).getByRole('button', { name: 'Delete WANDB_API_KEY' })).toBeTruthy()
  expect(screen.queryByText('Set by organization admins')).toBeNull()
  expect(document.body.textContent).not.toContain(LEAKED)
})

it.each([
  { who: 'an orbit admin', agent: { level: 'orbit' as const, permissions: orbitAdmin } },
  {
    who: 'the user of a personal agent',
    agent: {
      level: 'personal' as const,
      permissions: allAgentPermissions.filter((permission) => permission !== 'orbits'),
    },
  },
])('locks the organization block for $who and lets them change own secrets', async ({ agent }) => {
  showSecrets(false, agent)
  await loaded()
  expect(screen.getByText('Set by organization admins')).toBeTruthy()
  expect(screen.queryByRole('button', { name: /Add secret/ })).toBeNull()
  expect(within(organizationBlock()).queryByRole('button')).toBeNull()
  expect(screen.getByRole('button', { name: /Create secret/ })).toBeTruthy()
  expect(within(ownBlock()).getAllByRole('button')).toHaveLength(2)
})

it('shows an organization admin only the names of a personal agent own secrets', async () => {
  showSecrets(true, {
    level: 'personal',
    owner_id: 'priya',
    owner_name: 'Priya Nair',
    permissions: withoutOwn,
  })
  await loaded()
  expect(screen.getByText('Added by Priya Nair. Only the names are shown.')).toBeTruthy()
  expect(screen.queryByRole('button', { name: /Create secret/ })).toBeNull()
  expect(within(ownBlock()).queryByRole('button')).toBeNull()
  expect(within(ownBlock()).getByText('WANDB_API_KEY')).toBeTruthy()
  expect(screen.getByRole('button', { name: /Add secret/ })).toBeTruthy()
  expect(document.body.textContent).not.toContain(LEAKED)
})

it('lets nothing be added to a retired agent and keeps taking away and Delete', async () => {
  showSecrets(true, { status: 'retired' })
  await loaded()
  expect(screen.queryByRole('button', { name: /Add secret/ })).toBeNull()
  expect(screen.queryByRole('button', { name: /Create secret/ })).toBeNull()
  expect(within(organizationBlock()).getAllByRole('button', { name: /^Remove / })).toHaveLength(2)
  expect(within(ownBlock()).queryByRole('button', { name: /^Settings of/ })).toBeNull()
  expect(within(ownBlock()).getByRole('button', { name: 'Delete WANDB_API_KEY' })).toBeTruthy()
  expect(screen.queryByText('Set by organization admins')).toBeNull()
})

it('says so in one line when the client did not declare secrets', async () => {
  showSecrets(true, { capabilities: { skills: { version: 1 } } })
  expect(await screen.findByText('The client of Orbie does not support secrets.')).toBeTruthy()
  expect(screen.queryByRole('table')).toBeNull()
  expect(api.agentSecrets.listGiven).not.toHaveBeenCalled()
  expect(api.agentSecrets.listOwn).not.toHaveBeenCalled()
})

it('takes a secret away after the confirm', async () => {
  const take = vi.spyOn(api.agentSecrets, 'take').mockResolvedValue()
  showSecrets(true)
  await loaded()
  await fireEvent.click(screen.getByRole('button', { name: 'Remove GITHUB_TOKEN from Orbie' }))
  await screen.findByText('Remove GITHUB_TOKEN from Orbie?')
  await fireEvent.click(screen.getByRole('button', { name: 'Remove' }))
  await vi.waitFor(() => expect(take).toHaveBeenCalledWith('acme', orbie.id, 'github-token'))
})

it('deletes an own secret after the confirm', async () => {
  const remove = vi.spyOn(api.agentSecrets, 'deleteOwn').mockResolvedValue()
  showSecrets(true)
  await loaded()
  await fireEvent.click(screen.getByRole('button', { name: 'Delete WANDB_API_KEY' }))
  const message = await screen.findByText('It is deleted from Orbie and cannot be undone.')
  const dialog = message.closest('[role="alertdialog"], [role="dialog"]') as HTMLElement
  expect(within(dialog).getByText('Delete WANDB_API_KEY?')).toBeTruthy()
  await fireEvent.click(within(dialog).getByRole('button', { name: 'Delete' }))
  await vi.waitFor(() => expect(remove).toHaveBeenCalledWith('acme', orbie.id, 'wandb'))
})

it('adds the organization secrets the agent does not have yet', async () => {
  const github = { ...slack, id: 'github-token', name: 'GITHUB_TOKEN' }
  vi.spyOn(api.agentSecrets, 'list').mockResolvedValue([github, slack])
  const give = vi.spyOn(api.agentSecrets, 'give').mockResolvedValue(given)
  showSecrets(true)
  await loaded()
  await fireEvent.click(screen.getByRole('button', { name: /Add secret/ }))
  await screen.findByText('Secrets of the organization')
  await fireEvent.click(document.querySelector('[data-pc-name="multiselect"]')!)
  expect(screen.getAllByRole('option').map((option) => option.textContent)).toEqual([
    'SLACK_WEBHOOK',
  ])
  await fireEvent.click(screen.getByRole('option', { name: 'SLACK_WEBHOOK' }))
  await fireEvent.click(screen.getByRole('button', { name: 'Add' }))
  await vi.waitFor(() => expect(give).toHaveBeenCalledWith('acme', orbie.id, ['slack']))
})

it('links to the organization Secrets tab when no secret is left to add', async () => {
  vi.spyOn(api.agentSecrets, 'list').mockResolvedValue([
    { ...slack, id: 'github-token', name: 'GITHUB_TOKEN' },
    { ...slack, id: 'warehouse', name: 'WAREHOUSE_READONLY' },
  ])
  showSecrets(true)
  await loaded()
  await fireEvent.click(screen.getByRole('button', { name: /Add secret/ }))
  expect(await screen.findByText('No secrets to add.')).toBeTruthy()
  expect(screen.getByRole('link', { name: 'Open Secrets' }).getAttribute('href')).toBe('/s/acme')
})

it('opens Secret settings of an own secret without its value', async () => {
  showSecrets(true)
  await loaded()
  await fireEvent.click(screen.getByRole('button', { name: 'Settings of WANDB_API_KEY' }))
  const key = (await screen.findByLabelText('Secret key')) as HTMLInputElement
  expect(key.value).toBe('')
  expect((screen.getByLabelText('Name') as HTMLInputElement).value).toBe('WANDB_API_KEY')
  expect(screen.queryByText('Agents')).toBeNull()
  expect(document.body.textContent).not.toContain(LEAKED)
})
