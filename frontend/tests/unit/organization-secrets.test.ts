import { cleanup, fireEvent, render, screen, within } from '@testing-library/vue'
import userEvent from '@testing-library/user-event'
import { createPinia } from 'pinia'
import PrimeVue from 'primevue/config'
import ConfirmationService from 'primevue/confirmationservice'
import ConfirmDialog from 'primevue/confirmdialog'
import ToastService from 'primevue/toastservice'
import Tooltip from 'primevue/tooltip'
import { afterEach, beforeEach, describe, expect, it, vi } from 'vitest'
import { defineComponent, h, type Component } from 'vue'
import { createMemoryHistory, createRouter } from 'vue-router'
import OrganizationSecrets from '@/components/organizations/OrganizationSecrets.vue'
import OrganizationTabs from '@/components/organizations/OrganizationTabs.vue'
import SecretSettingsDialog from '@/components/agent-secrets/SecretSettingsDialog.vue'
import CreateSecretDialog from '@/components/agent-secrets/CreateSecretDialog.vue'
import { api } from '@/lib/api'
import { PermissionEnum } from '@/lib/api/api.interfaces'
import type { OrganizationSecret } from '@/lib/api/agent-secrets/interfaces'
import {
  deleteSecretText,
  namesOnlyNote,
  removedAgentsWarning,
  secretNameError,
} from '@/lib/agent-secrets/secrets'
import { sceneData } from '@/stories/organization/fixtures'
import { manyAgents, notPairedAgent, orbie } from '@/stories/agents/fixtures'
import { ORGANIZATION_ID } from '@/stories/skills/fixtures'
import {
  organizationSecret,
  sceneOwnSecrets,
  sceneSecrets,
  secretSceneAgents,
} from '@/stories/secrets/fixtures'
import { useOrganizationStore } from '@/stores/organization'

const LEAKED = 'leaked-secret-value'
const roster = secretSceneAgents({ page: 'secrets', retiredLumen: true })
const [orbieAgent, lumenAgent, codieAgent] = roster
const agents = [
  ...roster,
  {
    ...manyAgents[2]!,
    organization_id: ORGANIZATION_ID,
    capabilities: { secrets: { version: 1 } },
  },
  { ...manyAgents[3]!, organization_id: ORGANIZATION_ID, capabilities: {} },
  {
    ...notPairedAgent,
    organization_id: ORGANIZATION_ID,
    capabilities: { secrets: { version: 1 } },
  },
]
const records = sceneSecrets({ page: 'secrets', retiredLumen: true }, roster)
// The server never sends a value; a stray one must still never reach the page.
const secrets = records.map(
  (record) => ({ ...organizationSecret(record, roster), value: LEAKED }) as OrganizationSecret,
)
const githubToken = secrets[0]!

beforeEach(() => {
  vi.stubGlobal('matchMedia', () => ({
    matches: false,
    addEventListener: vi.fn(),
    removeEventListener: vi.fn(),
  }))
  vi.stubGlobal(
    'ResizeObserver',
    class {
      observe() {}
      unobserve() {}
      disconnect() {}
    },
  )
})

afterEach(() => {
  cleanup()
  vi.restoreAllMocks()
  vi.unstubAllGlobals()
})

function show(component: Component, props: Record<string, unknown> = {}, pinia = createPinia()) {
  const router = createRouter({
    history: createMemoryHistory(),
    routes: [{ path: '/:pathMatch(.*)*', name: 'any', component: { render: () => null } }],
  })
  const host = defineComponent(() => () => [h(component, props), h(ConfirmDialog)])
  return render(host, {
    global: {
      plugins: [pinia, router, [PrimeVue, { unstyled: true }], ToastService, ConfirmationService],
      directives: { tooltip: Tooltip },
      stubs: { UiPageLoader: true },
    },
  })
}

function organizationPinia(secretPermissions: PermissionEnum[]) {
  const { organization, details } = sceneData({})
  organization.permissions = { ...organization.permissions, agent_secret: secretPermissions }
  const pinia = createPinia()
  const store = useOrganizationStore(pinia)
  store.availableOrganizations = [organization]
  store.setCurrentOrganizationId(organization.id)
  store.organizationDetails = details
  return pinia
}

function inputOf(label: string): HTMLInputElement {
  return screen.getByLabelText(label) as HTMLInputElement
}

async function openAgentOptions(): Promise<void> {
  await fireEvent.click(document.querySelector('[data-pc-name="multiselect"]')!)
}

function optionNames(): string[] {
  return screen.getAllByRole('option').map((option) => option.textContent ?? '')
}

function noValueShown(): void {
  expect(document.body.textContent).not.toContain(LEAKED)
  for (const input of document.querySelectorAll('input')) expect(input.value).not.toContain(LEAKED)
}

describe('texts', () => {
  it('names only the active agents in the delete confirm', () => {
    expect(deleteSecretText(githubToken)).toEqual({
      header: 'Delete GITHUB_TOKEN?',
      message:
        'It is deleted from the organization and from the agents it is assigned to: Orbie and Codie.',
    })
    const retiredOnly = {
      ...githubToken,
      agents: githubToken.agents.filter((agent) => agent.retired),
    }
    expect(retiredOnly.agents).toHaveLength(1)
    expect(deleteSecretText(retiredOnly).message).toBe('It is deleted from the organization.')
  })

  it('warns about the agents taken out', () => {
    expect(removedAgentsWarning([], 'X')).toBeNull()
    expect(removedAgentsWarning(['Orbie'], 'GITHUB_TOKEN')).toEqual({
      title: 'Orbie has GITHUB_TOKEN.',
      description: 'Once saved, Orbie loses it.',
    })
    expect(removedAgentsWarning(['Orbie', 'Codie'], 'X')?.description).toBe(
      'Once saved, they lose it.',
    )
  })

  it('accepts names a harness can pass on as environment variables', () => {
    expect(secretNameError('GITHUB_TOKEN')).toBeNull()
    expect(secretNameError('_private2')).toBeNull()
    expect(secretNameError('')).toBeNull()
    expect(secretNameError('2FA')).toMatch(/do not start with a digit/)
    expect(secretNameError('API-KEY')).toMatch(/letters, digits and _/)
    expect(secretNameError('A'.repeat(256))).toMatch(/at most 255/)
  })

  it('says who added the own secrets that are shown by name only', () => {
    const own = sceneOwnSecrets()
    const personal = { ...orbie, level: 'personal' as const, owner_name: 'Priya Nair' }
    expect(namesOnlyNote(own, personal)).toBe('Added by Priya Nair. Only the names are shown.')
    const two = [...own, { ...own[0]!, id: 'x', created_by: 'Maya Chen' }, own[0]!]
    expect(namesOnlyNote(two, personal)).toBe(
      'Added by Priya Nair and Maya Chen. Only the names are shown.',
    )
    expect(namesOnlyNote([], personal)).toBe('Added by Priya Nair. Only the names are shown.')
    expect(namesOnlyNote([], { ...personal, owner_name: null })).toBe('Only the names are shown.')
  })
})

describe('Secrets tab', () => {
  function mockLists(list: OrganizationSecret[]) {
    vi.spyOn(api.agentSecrets, 'list').mockResolvedValue(list)
    vi.spyOn(api.agents, 'list').mockResolvedValue(agents)
  }

  it('shows the tab to those who may list secrets only', () => {
    show(OrganizationTabs, {}, organizationPinia([PermissionEnum.list]))
    expect(screen.getByText('Secrets')).toBeTruthy()
    cleanup()
    show(OrganizationTabs, {}, organizationPinia([]))
    expect(screen.queryByText('Secrets')).toBeNull()
  })

  it('lists the secrets with tags and agents and never a value', async () => {
    mockLists(secrets)
    show(OrganizationSecrets, {}, organizationPinia([PermissionEnum.list]))
    await screen.findByRole('heading', { name: 'Secrets (3)' })
    const row = screen.getByRole('row', { name: /GITHUB_TOKEN/ })
    expect(within(row).getByText('repo')).toBeTruthy()
    expect(within(row).getByRole('link', { name: 'Orbie' })).toBeTruthy()
    expect(within(row).getByRole('link', { name: 'Codie' })).toBeTruthy()
    expect(within(screen.getByRole('row', { name: /SLACK_WEBHOOK/ })).getByText('—')).toBeTruthy()
    expect(screen.getAllByRole('columnheader').map((cell) => cell.textContent)).toEqual([
      'Name',
      'Tags',
      'Agents',
      'Updated',
      '',
    ])
    noValueShown()
  })

  it('offers to create the first secret when there is none', async () => {
    mockLists([])
    show(OrganizationSecrets, {}, organizationPinia([PermissionEnum.list]))
    expect(await screen.findByText('No secrets yet')).toBeTruthy()
    await fireEvent.click(screen.getByRole('button', { name: /Create secret/ }))
    expect(await screen.findByText('Create a new secret')).toBeTruthy()
  })

  it('opens Secret settings from the gear without the value', async () => {
    mockLists(secrets)
    show(OrganizationSecrets, {}, organizationPinia([PermissionEnum.list]))
    await fireEvent.click(await screen.findByRole('button', { name: 'Settings of GITHUB_TOKEN' }))
    expect(await screen.findByText('Secret settings')).toBeTruthy()
    expect(inputOf('Name').value).toBe('GITHUB_TOKEN')
    expect(inputOf('Secret key').value).toBe('')
    noValueShown()
  })
})

describe('Create a new secret', () => {
  it('creates a secret with its tags and an active agent that declared secrets', async () => {
    const create = vi.spyOn(api.agentSecrets, 'create').mockResolvedValue(githubToken)
    show(CreateSecretDialog, { organizationId: ORGANIZATION_ID, agents })
    await screen.findByRole('dialog')
    const submit = screen.getByRole<HTMLButtonElement>('button', { name: 'Create' })
    expect(submit.disabled).toBe(true)
    await fireEvent.update(inputOf('Name'), '2FA')
    await fireEvent.update(inputOf('Secret key'), 's3cret')
    expect(screen.getByText(/do not start with a digit/)).toBeTruthy()
    expect(submit.disabled).toBe(true)
    await fireEvent.update(inputOf('Name'), 'SLACK_WEBHOOK')
    expect(submit.disabled).toBe(false)
    await openAgentOptions()
    const names = optionNames()
    expect(names.some((name) => name.includes('Orbie'))).toBe(true)
    expect(names.some((name) => name.includes('Glimmer'))).toBe(true)
    for (const name of ['Lumen', 'Pixel', notPairedAgent.name])
      expect(names.some((option) => option.includes(name))).toBe(false)
    await fireEvent.click(screen.getByRole('option', { name: /Orbie/ }))
    await fireEvent.click(submit)
    await vi.waitFor(() =>
      expect(create).toHaveBeenCalledWith(ORGANIZATION_ID, {
        name: 'SLACK_WEBHOOK',
        value: 's3cret',
        tags: [],
        agent_ids: [orbieAgent!.id],
      }),
    )
  })

  it('creates an own secret without an Agents field', async () => {
    const createOwn = vi
      .spyOn(api.agentSecrets, 'createOwn')
      .mockResolvedValue(sceneOwnSecrets()[0]!)
    show(CreateSecretDialog, { organizationId: ORGANIZATION_ID, owner: orbieAgent })
    await screen.findByRole('dialog')
    expect(screen.queryByText('Agents')).toBeNull()
    await fireEvent.update(inputOf('Name'), 'WANDB_API_KEY')
    await fireEvent.update(inputOf('Secret key'), 'k')
    await fireEvent.click(screen.getByRole('button', { name: 'Create' }))
    await vi.waitFor(() =>
      expect(createOwn).toHaveBeenCalledWith(ORGANIZATION_ID, orbieAgent!.id, {
        name: 'WANDB_API_KEY',
        value: 'k',
        tags: [],
      }),
    )
  })
  it('adds a typed tag on Enter and offers tags already used', async () => {
    const createOwn = vi
      .spyOn(api.agentSecrets, 'createOwn')
      .mockResolvedValue(sceneOwnSecrets()[0]!)
    show(CreateSecretDialog, {
      organizationId: ORGANIZATION_ID,
      owner: orbieAgent,
      knownTags: ['ml-alerts', 'repo'],
    })
    await screen.findByRole('dialog')
    const user = userEvent.setup()
    const tagsInput = inputOf('Tags')
    await user.type(tagsInput, 'alerts')
    await vi.waitFor(() => expect(tagsInput.getAttribute('aria-expanded')).toBe('true'))
    expect(optionNames().filter(Boolean)).toEqual(['alerts', 'ml-alerts'])
    await user.keyboard('{Enter}')
    await fireEvent.update(inputOf('Name'), 'SLACK_WEBHOOK')
    await fireEvent.update(inputOf('Secret key'), 'hook')
    // Enter before any suggestion shows adds the tag and does not submit the form.
    await user.type(tagsInput, 'team{Enter}')
    expect(createOwn).not.toHaveBeenCalled()
    await fireEvent.click(screen.getByRole('button', { name: 'Create' }))
    await vi.waitFor(() =>
      expect(createOwn).toHaveBeenCalledWith(ORGANIZATION_ID, orbieAgent!.id, {
        name: 'SLACK_WEBHOOK',
        value: 'hook',
        tags: ['alerts', 'team'],
      }),
    )
  })
})

describe('Secret settings', () => {
  const props = { organizationId: ORGANIZATION_ID, secret: githubToken, agents }

  it('shows a mask and the eye shows only what is typed now', async () => {
    const update = vi.spyOn(api.agentSecrets, 'update').mockResolvedValue(githubToken)
    show(SecretSettingsDialog, props)
    await screen.findByRole('dialog')
    const key = inputOf('Secret key')
    expect(key.value).toBe('')
    expect(key.placeholder).toBe('*'.repeat(15))
    expect(key.type).toBe('password')
    await fireEvent.click(document.querySelector('[data-pc-section="unmaskicon"]')!)
    expect(key.type).toBe('text')
    expect(key.value).toBe('')
    await fireEvent.update(key, 'new-token')
    expect(key.value).toBe('new-token')
    noValueShown()
    await fireEvent.click(screen.getByRole('button', { name: 'Save changes' }))
    await vi.waitFor(() =>
      expect(update).toHaveBeenCalledWith(ORGANIZATION_ID, 'github-token', { value: 'new-token' }),
    )
  })

  it('never lists a retired agent and keeps it out of the warning', async () => {
    show(SecretSettingsDialog, props)
    await screen.findByRole('dialog')
    await openAgentOptions()
    const names = optionNames()
    expect(names.some((name) => name.includes('Orbie'))).toBe(true)
    expect(names.some((name) => name.includes('Lumen'))).toBe(false)
    expect(screen.queryByText(/Lumen has/)).toBeNull()
  })

  it('warns about an agent taken out and saves the agents that stay', async () => {
    const update = vi.spyOn(api.agentSecrets, 'update').mockResolvedValue(githubToken)
    show(SecretSettingsDialog, props)
    await screen.findByRole('dialog')
    await openAgentOptions()
    await fireEvent.click(screen.getByRole('option', { name: /Orbie/ }))
    expect(await screen.findByText('Orbie has GITHUB_TOKEN.')).toBeTruthy()
    expect(screen.getByText('Once saved, Orbie loses it.')).toBeTruthy()
    await fireEvent.click(screen.getByRole('button', { name: 'Save changes' }))
    await vi.waitFor(() =>
      expect(update).toHaveBeenCalledWith(ORGANIZATION_ID, 'github-token', {
        agent_ids: [codieAgent!.id],
      }),
    )
  })

  it('deletes the secret after a confirm that never names a retired agent', async () => {
    const remove = vi.spyOn(api.agentSecrets, 'delete').mockResolvedValue()
    show(SecretSettingsDialog, props)
    await screen.findByRole('dialog')
    await fireEvent.click(screen.getByRole('button', { name: 'Delete secret' }))
    const message = await screen.findByText(/It is deleted from the organization/)
    expect(message.textContent).toBe(
      'It is deleted from the organization and from the agents it is assigned to: Orbie and Codie.',
    )
    expect(message.textContent).not.toContain(lumenAgent!.name)
    const confirm = message.closest('[role="alertdialog"], [role="dialog"]') as HTMLElement
    await fireEvent.click(within(confirm).getByRole('button', { name: 'Delete' }))
    await vi.waitFor(() => expect(remove).toHaveBeenCalledWith(ORGANIZATION_ID, 'github-token'))
  })

  it('has no Agents and no Delete secret for an own secret', async () => {
    const own = sceneOwnSecrets()[0]!
    const updateOwn = vi.spyOn(api.agentSecrets, 'updateOwn').mockResolvedValue(own)
    show(SecretSettingsDialog, { organizationId: ORGANIZATION_ID, secret: own, owner: orbieAgent })
    await screen.findByRole('dialog')
    expect(screen.queryByText('Agents')).toBeNull()
    expect(screen.queryByRole('button', { name: 'Delete secret' })).toBeNull()
    await fireEvent.update(inputOf('Name'), 'WANDB_KEY')
    await fireEvent.click(screen.getByRole('button', { name: 'Save changes' }))
    await vi.waitFor(() =>
      expect(updateOwn).toHaveBeenCalledWith(ORGANIZATION_ID, orbieAgent!.id, 'wandb-api-key', {
        name: 'WANDB_KEY',
      }),
    )
  })
})
