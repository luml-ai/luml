import type { Locator, Page, Request } from '@playwright/test'
import { test, expect } from './fixtures/test'
import type { ApiMocks } from './fixtures/api-mocks'
import type { AgentPermission, OrganizationAgent } from '@/lib/api/agents/interfaces'
import {
  ORG_ID,
  ORBIT_ID,
  ORBIT_ID_2,
  BUCKET_ID,
  USER_FIXTURE,
  makeBucketSecret,
  makeMember,
  makeOrbit,
  makeOrbitDetails,
  makeOrganization,
  makeOrganizationDetails,
} from './fixtures/data'

const orgPath = `**/v1/organizations/${ORG_ID}`
const agentsPath = orgPath + '/agents'
const adminPermissions: AgentPermission[] = [
  'edit',
  'role',
  'memory',
  'own_skills',
  'own_secrets',
  'pair',
  'update_client',
  'orbits',
  'retire',
  'delete',
]
const agent = {
  id: '3d9c47a2-6b1e-4f08-9c52-a17e04d6b8f3',
  organization_id: ORG_ID,
  name: 'Shiny 01',
  character: 'codie',
  color: 'pink',
  bucket_secret_id: BUCKET_ID,
  status: 'not_paired',
  level: 'organization',
  owner_id: null,
  owner_name: null,
  permissions: adminPermissions,
  harness: null,
  created_at: '2026-11-09T12:00:00Z',
}

async function setupOrganization(api: ApiMocks, role: 'owner' | 'admin' | 'member' = 'owner') {
  const org = makeOrganization()
  const permissions =
    role === 'member'
      ? { organization: [], agent: ['list', 'read'] }
      : { ...org.permissions, agent: ['list', 'read', 'create', 'update', 'delete'] }
  await api.get('**/v1/auth/users/me', USER_FIXTURE)
  await api.get('**/v1/users/me/organizations', [{ ...org, role, permissions }])
  await api.get('**/v1/users/me/invitations', [])
  await api.get('**/v1/users/me/invitations/ownership-transfers', [])
  await api.post(orgPath + '/ownership-transfer-notices/read', [])
  await api.get(orgPath + '/ownership-transfers/pending', null)
  await api.get(orgPath + '/orbits', [])
  await api.get(orgPath, makeOrganizationDetails())
  await api.get(orgPath + '/bucket-secrets', [makeBucketSecret({ bucket_name: 'checkpoints' })])
  await api.get(agentsPath, [])
}

async function copyManually(page: Page, dialog: Locator, expectedKey: string): Promise<void> {
  await page.evaluate(() => {
    const clipboard = navigator.clipboard
    const write = clipboard.writeText.bind(clipboard)
    clipboard.writeText = async () => {
      clipboard.writeText = write
      throw new DOMException('Clipboard access denied', 'NotAllowedError')
    }
  })
  await dialog.getByRole('button', { name: 'Copy pairing key' }).click()
  const field = dialog.getByRole('textbox', { name: 'Pairing key' })
  await field.press('ControlOrMeta+a')
  await field.press('ControlOrMeta+c')
  await expect.poll(() => page.evaluate(() => navigator.clipboard.readText())).toBe(expectedKey)
  await page.evaluate(() => navigator.clipboard.writeText(''))
}

test('admin creates an agent, copies its key once, and can replace a hidden key', async ({
  page,
  context,
  apiMocks,
}) => {
  await setupOrganization(apiMocks, 'admin')
  await apiMocks.get(
    orgPath,
    makeOrganizationDetails({
      members: [makeMember({ role: 'admin', user: { ...USER_FIXTURE, full_name: null } })],
    }),
  )
  await context.grantPermissions(['clipboard-read', 'clipboard-write'])
  const firstKey = 'pair_test_first_key_for_integration_12345'
  const replacement = 'pair_test_replacement_key_for_integration_67890'
  let payload: unknown
  await apiMocks.get(agentsPath, () => (payload ? [agent] : []))
  await apiMocks.post(agentsPath, (request: Request) => {
    payload = request.postDataJSON()
    return { agent, pairing_key: firstKey }
  })
  await apiMocks.post(agentsPath + '/' + agent.id + '/regenerate-key', {
    agent,
    pairing_key: replacement,
  })
  await page.goto(`/organization/${ORG_ID}`)
  await expect(page.getByRole('heading', { name: USER_FIXTURE.email })).toBeVisible()
  const add = page.getByRole('button', { name: 'Add agent' })
  await add.click()
  const dialog = page.getByRole('dialog', { name: 'Add agent' })
  const create = dialog.getByRole('button', { name: 'Create', exact: true })
  await expect(create).toBeDisabled()
  await dialog.getByLabel('Name').fill('  Shiny 01  ')
  await dialog.getByRole('button', { name: 'codie' }).click()
  await dialog.getByRole('button', { name: 'pink' }).click()
  await expect(create).toBeDisabled()
  await dialog.getByRole('combobox', { name: /Bucket for memory checkpoints/ }).click()
  await page.getByRole('option', { name: 'checkpoints' }).click()
  await create.click()

  const pair = page.getByRole('dialog', { name: 'Pair agent' })
  await expect(pair.getByText('Waiting for Shiny 01 to connect.')).toBeVisible()
  expect(payload).toEqual({
    name: agent.name,
    color: agent.color,
    character: agent.character,
    bucket_secret_id: BUCKET_ID,
    level: 'organization',
  })
  await copyManually(page, pair, firstKey)
  await pair.getByRole('button', { name: 'Copy pairing key' }).click()
  await expect(pair.getByRole('button', { name: 'Pairing key copied' })).toBeVisible()
  expect(await page.evaluate(() => navigator.clipboard.readText())).toBe(firstKey)
  await pair.getByRole('button', { name: 'Done' }).click()
  await expect(add).toBeDisabled()
  await expect(page.getByRole('row', { name: /Shiny 01.*Not paired/ })).toBeVisible()
  await expect(
    page.locator('.limits .item').filter({ hasText: 'agents limit per organization' }),
  ).toContainText('1/1')
  await page.getByRole('button', { name: 'Continue pairing' }).click()
  await expect(pair.getByLabel('Pairing key', { exact: true })).toBeDisabled()
  await expect(pair.getByLabel('Pairing key', { exact: true })).not.toHaveValue(firstKey)
  await expect(pair.getByRole('button', { name: 'Copy pairing key' })).toBeHidden()
  await pair.getByRole('button', { name: 'Regenerate key' }).click()
  await copyManually(page, pair, replacement)
  await pair.getByRole('button', { name: 'Copy pairing key' }).click()
  expect(await page.evaluate(() => navigator.clipboard.readText())).toBe(replacement)
})

test('validates a new secret, assigns it to a capable agent and never refills its value', async ({
  page,
  apiMocks,
}) => {
  await setupOrganization(apiMocks, 'admin')
  const org = makeOrganization()
  await apiMocks.get('**/v1/users/me/organizations', [
    {
      ...org,
      role: 'admin',
      permissions: { ...org.permissions, agent_secret: ['list', 'create', 'update'] },
    },
  ])
  await apiMocks.get(agentsPath, [
    { ...agent, status: 'offline', capabilities: { secrets: { version: 1 } } },
    { ...agent, id: 'unsupported', name: 'Unsupported', status: 'online', capabilities: {} },
  ])
  const secret = {
    id: 'secret-one',
    name: 'DEMO_KEY',
    tags: ['demo'],
    agents: [{ ...agent, agent_id: agent.id, retired: false }],
    created_at: agent.created_at,
    updated_at: agent.created_at,
  }
  let payload: unknown
  await apiMocks.get(orgPath + '/secrets', () => (payload ? [secret] : []))
  await apiMocks.post(orgPath + '/secrets', (request: Request) => {
    payload = request.postDataJSON()
    return secret
  })

  await page.goto(`/organization/${ORG_ID}/secrets`)
  await page.getByRole('button', { name: 'Create secret' }).click()
  const dialog = page.getByRole('dialog', { name: 'Create a new secret' })
  const create = dialog.getByRole('button', { name: 'Create', exact: true })
  const name = dialog.getByLabel('Name')
  await name.fill('1-invalid')
  await dialog.getByLabel('Secret key').fill('fake-test-value')
  await expect(name).toHaveAttribute('aria-invalid', 'true')
  await expect(create).toBeDisabled()
  await name.fill(secret.name)
  const tags = dialog.getByLabel('Tags')
  await tags.fill('demo')
  await tags.press('Enter')
  await dialog.getByLabel('Agents').click()
  await expect(page.getByRole('option', { name: 'Unsupported' })).toHaveCount(0)
  await page.getByRole('option', { name: agent.name }).click()
  await page.keyboard.press('Escape')
  await expect(dialog.getByText(agent.name, { exact: true })).toBeVisible()
  await create.click()
  await expect(page.getByRole('row', { name: /DEMO_KEY.*Shiny 01/ })).toBeVisible()
  expect(payload).toEqual({
    name: secret.name,
    value: 'fake-test-value',
    tags: secret.tags,
    agent_ids: [agent.id],
  })
  await page.getByRole('button', { name: 'Settings of DEMO_KEY' }).click()
  const settings = page.getByRole('dialog', { name: 'Secret settings' })
  await expect(settings.getByLabel('Secret key')).toHaveValue('')
  await settings.getByRole('button', { name: 'Show password' }).click()
  await expect(settings.getByLabel('Secret key')).toHaveValue('')
})

test('no bucket explains the disabled action; retired agents stay in their own collapsed group', async ({
  page,
  apiMocks,
}) => {
  await setupOrganization(apiMocks)
  await apiMocks.get(orgPath + '/bucket-secrets', [])
  await apiMocks.get(agentsPath, [{ ...agent, status: 'retired', harness: 'Mock' }])
  await page.goto(`/organization/${ORG_ID}`)
  await expect(page.getByText('Prisma needs a bucket. Add one in the Buckets tab.')).toBeVisible()
  await expect(page.getByRole('button', { name: 'Add agent' })).toBeDisabled()
  await expect(page.getByRole('heading', { name: 'Agents (0)' })).toBeVisible()
  await expect(page.getByText('No agents yet.')).toBeVisible()
  await expect(page.getByText(agent.name)).toBeHidden()
  await page.getByRole('button', { name: 'Retired (1)' }).click()
  await expect(page.getByText(agent.name)).toBeVisible()
  await expect(page.getByText('Mock')).toBeVisible()
  await expect(page.getByRole('button', { name: 'Continue pairing' })).toBeHidden()
})

test('member can reach the read-only agent list without reading restricted data', async ({
  page,
  apiMocks,
}) => {
  await setupOrganization(apiMocks, 'member')
  const restricted: string[] = []
  await apiMocks.get(orgPath, () => {
    restricted.push('details')
    return { status: 403 }
  })
  await apiMocks.get(orgPath + '/bucket-secrets', () => {
    restricted.push('buckets')
    return { status: 403 }
  })
  await apiMocks.get(agentsPath + '/' + agent.id + '/role', () => {
    restricted.push('role')
    return { status: 403 }
  })
  await apiMocks.get(agentsPath + '/' + agent.id + '/orbits', () => {
    restricted.push('agent orbits')
    return { status: 403 }
  })
  await apiMocks.get(agentsPath, [agent])
  await apiMocks.get(agentsPath + '/' + agent.id, {
    ...agent,
    permissions: [],
    status: 'offline',
    harness: 'mock',
    llm: null,
    client_version: '1.2.0',
    capabilities: { memory: { version: 1 } },
    paired_at: agent.created_at,
    last_seen_at: agent.created_at,
  })
  await page.goto(`/organization/${ORG_ID}/buckets`)
  await page.locator('.menu-link').filter({ hasText: 'Acme Corp' }).click()
  await page.getByRole('link', { name: 'Settings' }).click()
  await expect(page.getByRole('heading', { name: 'Agents (1)' })).toBeVisible()
  await expect(page.getByText(agent.name)).toBeVisible()
  await expect(
    page.getByRole('button', { name: /Add agent|Continue pairing|Invite member/ }),
  ).toHaveCount(0)
  await page.getByRole('link', { name: agent.name }).click()
  await expect(page.getByRole('tab', { name: 'Overview' })).toBeVisible()
  await expect(page.getByText('Offline', { exact: true })).toBeVisible()
  await expect(page.getByText(/Last seen/)).toBeVisible()
  await expect(page.getByText('v1.2.0', { exact: true })).toBeVisible()
  await expect(page.getByRole('tab', { name: 'Role' })).toHaveCount(0)
  await expect(page.getByRole('tab', { name: 'Orbits' })).toHaveCount(0)
  await expect(page.getByText('Danger zone')).toHaveCount(0)
  await expect(
    page.getByRole('button', { name: /Edit agent|Re-pair|Continue pairing/ }),
  ).toHaveCount(0)
  expect(restricted).toEqual([])
  await page.goto(`/organization/${ORG_ID}/buckets`)
  await expect(
    page.getByRole('heading', { name: 'Settings unavailable for your role' }),
  ).toBeVisible()
})

test('confirms a client update, shows its failure reason, and retries until the new version is declared', async ({
  page,
  apiMocks,
}) => {
  await setupOrganization(apiMocks, 'admin')
  const path = agentsPath + '/' + agent.id
  const target = '1.5.0'
  let version = '1.4.2'
  let update: OrganizationAgent['client_update'] = {
    status: 'available',
    version: target,
    reason: null,
  }
  const profile = () => ({
    ...agent,
    status: 'online',
    harness: 'mock',
    llm: null,
    paired_at: agent.created_at,
    last_seen_at: agent.created_at,
    capabilities: { update: { version: 1 } },
    client_version: version,
    client_update: update,
  })
  let requests = 0
  await apiMocks.get(path, profile)
  await apiMocks.post(path + '/update-client', (request: Request) => {
    expect(request.postDataJSON()).toEqual({ version: target })
    requests++
    update = { status: 'updating', version: target, reason: null }
    return profile()
  })
  await page.clock.install()
  await page.goto(`/organization/${ORG_ID}/agent/${agent.id}`)
  const available = page.getByRole('button', { name: 'Update to v1.5.0' })
  const dialog = page.getByRole('dialog', { name: 'Update the Prisma client to v1.5.0?' })
  const confirm = dialog.getByRole('button', { name: 'Update', exact: true })
  const updating = page.getByRole('button', { name: 'Updating to v1.5.0' })
  await available.click()
  await expect(dialog.getByText('Active sessions finish on the current version.')).toBeVisible()
  await dialog.getByRole('button', { name: 'Cancel' }).click()
  expect(requests).toBe(0)
  await available.click()
  await confirm.click()
  await expect(updating).toBeDisabled()
  expect(requests).toBe(1)

  const reason = 'the Prisma client could not write to its install folder.'
  update = { status: 'failed', version: target, reason }
  await page.clock.fastForward(10_000)
  await expect(page.getByText('Update failed: ' + reason)).toBeVisible()
  await expect(page.getByText('v1.4.2', { exact: true })).toBeVisible()
  await page.getByRole('button', { name: 'Retry update' }).click()
  await confirm.click()
  await expect(updating).toBeDisabled()
  expect(requests).toBe(2)
  version = target
  update = null
  await page.clock.fastForward(10_000)
  await expect(page.getByText('v1.5.0', { exact: true })).toBeVisible()
  await expect(updating).toHaveCount(0)
  await expect(available).toHaveCount(0)
})

test('admin manages the agent from its profile and returns to Members after deletion', async ({
  page,
  apiMocks,
}) => {
  await setupOrganization(apiMocks, 'admin')
  let current = {
    ...agent,
    permissions: ['edit', 'pair', 'retire', 'delete'],
    harness: 'mock',
    status: 'online',
    llm: null,
    capabilities: {},
    client_version: '1.2.0',
    paired_at: agent.created_at as string | null,
    last_seen_at: agent.created_at,
  }
  const path = agentsPath + '/' + agent.id
  let deleted = false
  await apiMocks.get(agentsPath, () => (deleted ? [] : [current]))
  await apiMocks.get(path, () => current)
  await apiMocks.get(
    orgPath + '/bucket-secrets/' + BUCKET_ID,
    makeBucketSecret({ bucket_name: 'checkpoints' }),
  )
  await apiMocks.patch(path, (request: Request) => {
    const change = request.postDataJSON()
    expect(change).toEqual({ name: 'Updated agent' })
    current = { ...current, ...change }
    return current
  })
  await apiMocks.post(path + '/re-pair', () => {
    current = { ...current, status: 'not_paired', paired_at: null }
    return { agent: current, pairing_key: 'pair_replacement_for_the_integration_test' }
  })
  await apiMocks.post(path + '/retire', () => {
    current = { ...current, status: 'retired' }
    return current
  })
  await apiMocks.post(path + '/delete-urls', [])
  await apiMocks.delete(path, () => {
    deleted = true
    return { status: 204 }
  })

  await page.clock.install()
  await page.goto(`/organization/${ORG_ID}`)
  await page.getByRole('link', { name: agent.name }).click()
  await page.getByRole('button', { name: 'Edit agent' }).click()
  const edit = page.getByRole('dialog', { name: 'Edit agent' })
  await edit.getByLabel('Name').fill('Updated agent')
  await edit.getByRole('button', { name: 'Save changes' }).click()
  await expect(page.getByRole('heading', { name: 'Updated agent' })).toBeVisible()
  await page.getByRole('button', { name: 'Re-pair' }).click()
  await page.getByRole('dialog').getByRole('button', { name: 'Re-pair' }).click()
  await expect(page.getByRole('button', { name: 'Copy pairing key' })).toBeVisible()
  await page.getByRole('button', { name: 'Done' }).click()
  await page.getByRole('button', { name: 'Continue pairing' }).click()
  await expect(page.getByRole('button', { name: 'Copy pairing key' })).toHaveCount(0)
  await expect(page.getByRole('button', { name: 'Regenerate key' })).toBeVisible()

  current = { ...current, status: 'online', paired_at: agent.created_at }
  await page.clock.fastForward(10_000)
  await expect(page.getByRole('dialog')).toHaveCount(0)
  await page.getByRole('button', { name: 'Retire agent' }).click()
  await page.getByRole('dialog').getByRole('button', { name: 'Retire', exact: true }).click()
  await expect(page.getByText('Retired', { exact: true })).toBeVisible()
  await expect(page.getByRole('button', { name: /Re-pair|Edit agent|Retire agent/ })).toHaveCount(0)
  await page.getByRole('button', { name: 'Delete agent' }).click()
  await page.getByRole('dialog').getByRole('button', { name: 'Delete', exact: true }).click()
  await expect(page).toHaveURL(new RegExp(`/organization/${ORG_ID}$`))
  await expect(page.getByText('No agents yet.')).toBeVisible()
})

test('failed creation preserves the form and leaves the agent slot free for retry', async ({
  page,
  apiMocks,
}) => {
  await setupOrganization(apiMocks)
  let attempts = 0
  await apiMocks.post(agentsPath, () => {
    attempts++
    return attempts === 1
      ? { status: 409, body: { detail: 'Agent could not be created.' } }
      : { agent, pairing_key: 'pair_second_attempt_key_for_tests' }
  })
  await page.goto(`/organization/${ORG_ID}`)
  await page.getByRole('button', { name: 'Add agent' }).click()
  const dialog = page.getByRole('dialog', { name: 'Add agent' })
  await dialog.getByLabel('Name').fill(agent.name)
  await dialog.getByRole('combobox').click()
  await page.getByRole('option', { name: 'checkpoints' }).click()
  await dialog.getByRole('button', { name: 'Create', exact: true }).click()
  await expect(page.getByText('Agent could not be created.', { exact: true })).toBeVisible()
  await expect(dialog.getByLabel('Name')).toHaveValue(agent.name)
  await expect(
    page.locator('.limits .item').filter({ hasText: 'agents limit per organization' }),
  ).toContainText('0/1')
  await dialog.getByRole('button', { name: 'Create', exact: true }).click()
  await expect(page.getByRole('dialog', { name: 'Pair agent' })).toBeVisible()
  expect(attempts).toBe(2)
})

test('Members reflects pairing and subsequent loss of contact while the tab stays open', async ({
  page,
  apiMocks,
}) => {
  await setupOrganization(apiMocks)
  let current = { ...agent, harness: null as string | null }
  await apiMocks.get(agentsPath, () => [current])
  await page.clock.install()
  await page.goto(`/organization/${ORG_ID}`)
  await page.getByRole('button', { name: 'Continue pairing' }).click()
  const dialog = page.getByRole('dialog', { name: 'Pair agent' })
  await expect(dialog).toBeVisible()

  current = { ...current, status: 'online', harness: 'mock' }
  await page.clock.fastForward(10_000)
  await expect(dialog).toBeHidden()
  const row = page.getByRole('row', { name: /Shiny 01/ })
  await expect(row).toContainText('Online')
  await expect(row).toContainText('mock')
  current.status = 'offline'
  await page.clock.fastForward(10_000)
  await expect(row).toContainText('Offline')
})

test('admin writes, imports, retries and clears the Role from the profile', async ({
  page,
  apiMocks,
}) => {
  await setupOrganization(apiMocks, 'admin')
  const profile = agentsPath + '/' + agent.id
  const active = { ...agent, status: 'offline', capabilities: {}, harness: 'mock' }
  let saved = ''
  let rejectFirstLoad = true
  let rejectNextSave = false
  const writes: string[] = []
  await apiMocks.get(profile, active)
  await apiMocks.get(profile + '/role', () => {
    if (rejectFirstLoad) {
      rejectFirstLoad = false
      return { status: 503, body: { detail: 'Role unavailable' } }
    }
    return JSON.stringify(saved)
  })
  await apiMocks.patch(profile, (request: Request) => {
    const { role } = request.postDataJSON()
    expect(request.postDataJSON()).toEqual({ role })
    writes.push(role)
    if (rejectNextSave) {
      rejectNextSave = false
      return { status: 503, body: { detail: 'Try again' } }
    }
    saved = role
    return active
  })

  await page.goto(`/organization/${ORG_ID}/agent/${agent.id}`)
  const roleTab = page.getByRole('tab', { name: 'Role' })
  await roleTab.click()
  const editor = page.getByRole('textbox', { name: 'Role' })
  const save = page.getByRole('button', { name: 'Save changes' })
  const importFile = page.getByRole('button', { name: 'Import file' })
  const file = page.locator('input[type=file]')
  await expect(page.getByRole('alert')).toHaveText(/Role unavailable/)
  await expect(editor).toHaveCount(0)
  await page.getByRole('button', { name: 'Retry' }).click()
  await expect(editor).toHaveAttribute(
    'placeholder',
    'Describe what this agent does and how it should work',
  )
  await expect(save).toBeDisabled()
  await editor.fill('Written in the editor')
  await page.getByRole('tab', { name: 'Overview' }).click()
  await roleTab.click()
  await expect(editor).toHaveValue('Written in the editor')
  await save.click()
  await expect(page.getByText("Shiny 01's Role is saved.", { exact: true })).toBeVisible()
  await expect(save).toBeDisabled()

  await editor.fill('Keep this draft')
  const imported = '# Instructions\n\nKeep the team’s notes.\n'
  const markdown = { name: 'agent.MD', mimeType: 'text/markdown', buffer: Buffer.from(imported) }
  const chooser = page.waitForEvent('filechooser')
  await importFile.click()
  await (await chooser).setFiles(markdown)
  const confirm = page.getByRole('dialog', { name: 'Import over your changes?' })
  await confirm.getByRole('button', { name: 'Cancel' }).click()
  await expect(editor).toHaveValue('Keep this draft')
  await file.setInputFiles(markdown)
  await confirm.getByRole('button', { name: 'Import', exact: true }).click()
  await expect(editor).toHaveValue(imported)
  expect(writes).toEqual(['Written in the editor'])
  rejectNextSave = true
  await save.click()
  await expect(page.getByText('Try again', { exact: true })).toBeVisible()
  await expect(editor).toHaveValue(imported)
  await save.click()
  await expect(importFile).toBeEnabled()
  await expect(save).toBeDisabled()
  expect(saved).toBe(imported)

  for (const [name, buffer] of [
    ['agent-notes.pdf', Buffer.from('not markdown')],
    ['binary.txt', Buffer.from([0xff])],
    ['null.md', Buffer.from([65, 0, 66])],
  ] as const) {
    await file.setInputFiles({ name, mimeType: 'application/octet-stream', buffer })
    await expect(
      page.getByText(`${name} is not a text file. Choose a .md or .txt file.`, { exact: true }),
    ).toBeVisible()
    await expect(editor).toHaveValue(imported)
    await expect(save).toBeDisabled()
  }

  await file.setInputFiles({
    name: 'large.md',
    mimeType: 'text/markdown',
    buffer: Buffer.alloc(1024 * 1024 + 1, 'a'),
  })
  await expect(page.getByText('Choose a file of at most 1 MiB.', { exact: true })).toBeVisible()
  await expect(editor).toHaveValue(imported)

  await file.setInputFiles({ name: 'clear.txt', mimeType: 'text/plain', buffer: Buffer.alloc(0) })
  await expect(editor).toHaveValue('')
  await save.click()
  await expect(importFile).toBeEnabled()
  await expect(save).toBeDisabled()
  expect(writes).toEqual(['Written in the editor', imported, imported, ''])
})

for (const status of ['not_paired', 'retired']) {
  test(`an admin can read the Role of a ${status} agent`, async ({ page, apiMocks }) => {
    await setupOrganization(apiMocks)
    const profile = agentsPath + '/' + agent.id
    const saved = status === 'retired' ? 'Previous instructions' : ''
    await apiMocks.get(profile, { ...agent, status, capabilities: {} })
    await apiMocks.get(profile + '/role', JSON.stringify(saved))
    await page.goto(`/organization/${ORG_ID}/agent/${agent.id}`)
    await page.getByRole('tab', { name: 'Role' }).click()
    const editor = page.getByRole('textbox', { name: 'Role' })
    await expect(editor).toHaveValue(saved)
    await expect(editor).toHaveAttribute('readonly', '')
    await expect(editor).toHaveAttribute('placeholder', 'No Role')
    await expect(page.getByRole('button', { name: /Import file|Save changes/ })).toHaveCount(0)
  })
}

for (const orgRole of ['admin', 'member'] as const) {
  const manager = orgRole === 'admin' ? 'organization admin' : 'orbit admin'
  test(`an ${manager} manages agent memberships from the profile and the orbit`, async ({
    page,
    apiMocks,
  }) => {
    await setupOrganization(apiMocks, orgRole)
    const active = {
      ...agent,
      status: 'offline',
      harness: 'mock',
      capabilities: {},
      permissions: orgRole === 'admin' ? adminPermissions : ['orbits'],
    }
    const orbit = makeOrbit()
    const otherOrbit = makeOrbit({
      id: ORBIT_ID_2,
      name: 'Research',
      role: 'member',
      permissions: { orbit: ['read', 'list'] },
    })
    let joined = false
    const orbitPath = orgPath + '/orbits/' + ORBIT_ID
    const profilePath = agentsPath + '/' + agent.id
    const membership = orbitPath + '/agents/' + agent.id
    await apiMocks.get(agentsPath, [active])
    await apiMocks.get(profilePath, active)
    await apiMocks.get(profilePath + '/orbits', () =>
      joined ? [{ id: orbit.id, name: orbit.name, added_at: agent.created_at }] : [],
    )
    await apiMocks.get(orgPath + '/orbits', [orbit, otherOrbit])
    if (orgRole === 'admin') {
      await apiMocks.get(orgPath, makeOrganizationDetails({ orbits: [orbit, otherOrbit] }))
    }
    await apiMocks.get(orbitPath, () =>
      makeOrbitDetails({ agents: joined ? [active] : [], total_members: joined ? 2 : 1 }),
    )
    await apiMocks.put(membership, () => {
      joined = true
      return { status: 204 }
    })
    await apiMocks.delete(membership, () => {
      joined = false
      return { status: 204 }
    })

    await page.goto(`/organization/${ORG_ID}/agent/${agent.id}`)
    await page.getByRole('tab', { name: 'Orbits' }).click()
    await page.getByRole('button', { name: 'Add to orbit' }).click()
    const add = page.getByRole('dialog', { name: 'Add to orbit' })
    await add.getByRole('combobox').click()
    if (orgRole === 'member') {
      await expect(page.getByRole('option', { name: 'Research' })).toHaveCount(0)
    }
    await page.getByRole('option', { name: orbit.name }).click()
    await page.keyboard.press('Escape')
    await add.getByRole('button', { name: 'Add', exact: true }).click()
    await expect(page.getByRole('heading', { name: 'Orbits (1)' })).toBeVisible()
    expect(joined).toBe(true)
    await page.getByRole('button', { name: 'Remove from orbit' }).click()
    const confirmation = page.getByText(`Remove ${agent.name} from ${orbit.name}?`, { exact: true })
    await expect(confirmation).toBeVisible()
    await page.getByRole('button', { name: 'Remove', exact: true }).click()
    await expect(page.getByRole('heading', { name: 'Orbits (0)' })).toBeVisible()
    expect(joined).toBe(false)

    if (orgRole === 'admin') {
      await page.goto(`/organization/${ORG_ID}/orbits-list`)
      await page.getByRole('button', { name: `Manage members of ${orbit.name}` }).click()
    } else {
      await page.locator('.orbit-popover-wrapper .menu-link').click()
      await page.getByRole('button', { name: 'Manage Orbit Members' }).click()
    }
    const manage = page.getByRole('dialog', { name: 'Manage Orbit Members' })
    const search =
      orgRole === 'admin'
        ? 'Search users and agents in organization'
        : 'Search agents in organization'
    await manage.getByPlaceholder(search).fill(agent.name)
    await page.getByRole('listbox').getByRole('option', { name: agent.name }).click()
    await page.keyboard.press('Escape')
    await manage.getByRole('button', { name: 'Add members' }).click()
    const row = manage.locator('.table-row').filter({ hasText: agent.name })
    await expect(row).toBeVisible()
    await expect(row.getByRole('combobox')).toHaveCount(0)
    expect(joined).toBe(true)
    const memberCount = page
      .locator('.users-list .row')
      .filter({ hasText: orbit.name })
      .locator('.cell')
      .nth(1)
    if (orgRole === 'admin') await expect(memberCount).toHaveText('2')
    await row.getByRole('button').click()
    await expect(confirmation).toBeVisible()
    await page.getByRole('button', { name: 'Remove', exact: true }).click()
    await expect(row).toHaveCount(0)
    if (orgRole === 'admin') await expect(memberCount).toHaveText('1')
    expect(joined).toBe(false)
  })
}
