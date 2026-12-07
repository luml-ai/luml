import { cleanup, fireEvent, render, screen, waitFor } from '@testing-library/vue'
import PrimeVue from 'primevue/config'
import { afterEach, expect, it, vi } from 'vitest'
import AgentProfileDialog, {
  type AgentProfileAction,
} from '@/components/agents/AgentProfileDialog.vue'
import { api } from '@/lib/api'
import type { OrganizationAgent } from '@/lib/api/agents/interfaces'

const toast = vi.hoisted(() => ({ add: vi.fn() }))
vi.mock('primevue', async (importOriginal) => ({
  ...(await importOriginal<typeof import('primevue')>()),
  useToast: () => toast,
}))
vi.mock('@/lib/api', () => ({
  api: {
    bucketSecrets: { getBucketSecret: vi.fn() },
    agents: {
      getMemory: vi.fn(),
      update: vi.fn(),
      updateClient: vi.fn(),
      rePair: vi.fn(),
      regenerateKey: vi.fn(),
      retire: vi.fn(),
      delete: vi.fn(),
    },
  },
}))

const agent: OrganizationAgent = {
  id: 'one',
  organization_id: 'org',
  name: 'Codie',
  character: 'codie',
  color: 'pink',
  bucket_secret_id: 'checkpoints',
  status: 'offline',
  level: 'organization',
  owner_id: null,
  owner_name: null,
  permissions: ['edit', 'role', 'memory', 'pair', 'update_client', 'orbits', 'retire', 'delete'],
  harness: 'mock',
  llm: null,
  client_version: '1.0',
  client_update: null,
  capabilities: {},
  paired_at: '2026-11-02T00:00:00Z',
  last_seen_at: '2026-11-02T00:00:00Z',
  created_at: '2026-11-02T00:00:00Z',
}
const awaitingRePair: OrganizationAgent = { ...agent, status: 'not_paired', paired_at: null }
const notPaired: OrganizationAgent = {
  ...awaitingRePair,
  harness: null,
  last_seen_at: null,
  client_version: null,
}

afterEach(() => {
  cleanup()
  vi.unstubAllGlobals()
})

function openDialog(action: AgentProfileAction, current = agent, pairingKey?: string) {
  return render(AgentProfileDialog, {
    props: { action, agent: current, pairingKey },
    global: { plugins: [[PrimeVue, { unstyled: true }]] },
  })
}

it('edits the existing name and avatar, preserves the bucket, and retains changes for retry', async () => {
  const identity = { name: 'Nova', character: 'glimmer', color: 'gold' } as const
  const updated = { ...agent, ...identity }
  vi.mocked(api.agents.getMemory, { partial: true }).mockResolvedValueOnce({
    bucket: 'team-checkpoints',
  })
  vi.mocked(api.agents.update)
    .mockRejectedValueOnce(new Error('Update failed'))
    .mockResolvedValueOnce(updated)
  const form = openDialog('edit')
  const name = await screen.findByRole<HTMLInputElement>('textbox', { name: /Name/ })
  expect(name.value).toBe('Codie')
  expect(screen.getByRole('button', { name: 'codie' }).getAttribute('aria-pressed')).toBe('true')
  expect(screen.getByRole('button', { name: 'pink' }).getAttribute('aria-pressed')).toBe('true')
  const bucket = screen.getByRole<HTMLInputElement>('textbox', { name: /Bucket/ })
  expect(bucket.disabled).toBe(true)
  await waitFor(() => expect(bucket.value).toBe('team-checkpoints'))
  expect(api.agents.getMemory).toHaveBeenCalledExactlyOnceWith('org', 'one')
  const save = screen.getByRole<HTMLButtonElement>('button', { name: 'Save changes' })
  expect(save.disabled).toBe(true)
  await fireEvent.click(screen.getByRole('button', { name: 'glimmer' }))
  await fireEvent.click(screen.getByRole('button', { name: 'gold' }))
  await fireEvent.update(name, '   ')
  expect(save.disabled).toBe(true)
  await fireEvent.update(name, ' Nova ')
  await fireEvent.click(save)
  await waitFor(() =>
    expect(toast.add).toHaveBeenCalledWith(expect.objectContaining({ detail: 'Update failed' })),
  )
  expect(form.emitted().updated).toBeUndefined()
  expect(name.value).toBe(' Nova ')
  await fireEvent.click(save)
  await waitFor(() => expect(form.emitted().updated).toEqual([[updated]]))
  expect(api.agents.update).toHaveBeenLastCalledWith('org', 'one', identity)
})

it('preserves another admin’s avatar changes made while editing the name', async () => {
  const form = openDialog('edit')
  const save = await screen.findByRole<HTMLButtonElement>('button', { name: 'Save changes' })
  expect(save.disabled).toBe(true)
  await form.rerender({ agent: { ...agent, color: 'blue' } })
  expect(save.disabled).toBe(true)
  await fireEvent.update(screen.getByRole('textbox', { name: /Name/ }), 'New name')
  await fireEvent.click(save)
  expect(api.agents.update).toHaveBeenCalledWith('org', 'one', { name: 'New name' })
})

it('shows the bucket name to the user of a personal agent without asking for admin-only data', async () => {
  vi.mocked(api.bucketSecrets.getBucketSecret).mockRejectedValue(new Error('Forbidden'))
  vi.mocked(api.agents.getMemory, { partial: true }).mockResolvedValueOnce({
    bucket: 'team-checkpoints',
  })
  const personal: OrganizationAgent = {
    ...agent,
    level: 'personal',
    owner_id: 'member',
    owner_name: 'Priya Nair',
    permissions: ['edit', 'role', 'memory', 'pair', 'update_client', 'retire', 'delete'],
  }
  openDialog('edit', personal)
  const bucket = await screen.findByRole<HTMLInputElement>('textbox', { name: /Bucket/ })
  await waitFor(() => expect(bucket.value).toBe('team-checkpoints'))
  expect(api.bucketSecrets.getBucketSecret).not.toHaveBeenCalled()
})

it('keeps the fixed bucket identifiable when its name cannot be loaded', async () => {
  vi.mocked(api.agents.getMemory).mockRejectedValueOnce(new Error('Unavailable'))
  openDialog('edit')
  const bucket = await screen.findByRole<HTMLInputElement>('textbox', { name: /Bucket/ })
  expect(bucket.value).toBe(agent.bucket_secret_id)
  expect(bucket.disabled).toBe(true)
  await fireEvent.update(screen.getByRole('textbox', { name: /Name/ }), 'New name')
  expect(screen.getByRole<HTMLButtonElement>('button', { name: 'Save changes' }).disabled).toBe(
    false,
  )
})

it('re-pairs only after confirmation and makes the replacement key available to copy', async () => {
  const key = 'pair_test_replacement_key_for_codie_to_connect'
  const response = { agent: awaitingRePair, pairing_key: key }
  vi.mocked(api.agents.rePair).mockResolvedValueOnce(response)
  const writeText = vi.fn().mockResolvedValue(undefined)
  vi.stubGlobal('navigator', Object.create(navigator, { clipboard: { value: { writeText } } }))
  const cancelled = openDialog('re-pair-confirm')
  await screen.findByRole('dialog', { name: 'Re-pair Codie?' })
  await fireEvent.click(screen.getByRole('button', { name: 'Cancel' }))
  expect(cancelled.emitted().close).toHaveLength(1)
  expect(api.agents.rePair).not.toHaveBeenCalled()
  cancelled.unmount()

  const dialog = openDialog('re-pair-confirm')
  await fireEvent.click(await screen.findByRole('button', { name: 'Re-pair' }))
  await waitFor(() => expect(dialog.emitted().rePaired).toEqual([[response]]))
  expect(api.agents.rePair).toHaveBeenCalledWith('org', 'one')

  await dialog.rerender({ action: 're-pair', agent: awaitingRePair, pairingKey: key })
  await screen.findByRole('dialog', { name: 'Re-pair Codie' })
  expect(screen.getByRole<HTMLInputElement>('textbox', { name: 'Pairing key' }).value).not.toBe(key)
  await fireEvent.click(screen.getByRole('button', { name: 'Copy pairing key' }))
  expect(writeText).toHaveBeenCalledWith(key)
  await fireEvent.click(screen.getByRole('button', { name: 'Done' }))
  expect(dialog.emitted().close).toHaveLength(1)
})

it('continues pairing with the old key hidden until Regenerate key is requested', async () => {
  const response = { agent: notPaired, pairing_key: 'pair_another_key_for_codie_to_connect' }
  vi.mocked(api.agents.regenerateKey).mockResolvedValueOnce(response)
  openDialog('continue-pairing', notPaired)
  await screen.findByRole('dialog', { name: 'Pair agent' })
  expect(screen.getByRole<HTMLInputElement>('textbox', { name: 'Pairing key' }).disabled).toBe(true)
  expect(screen.queryByRole('button', { name: 'Copy pairing key' })).toBeNull()
  expect(api.agents.regenerateKey).not.toHaveBeenCalled()
  await fireEvent.click(screen.getByRole('button', { name: 'Regenerate key' }))
  await screen.findByRole('button', { name: 'Copy pairing key' })
  expect(api.agents.regenerateKey).toHaveBeenCalledWith('org', 'one')
})

it('prevents a second retirement request while saving and returns the retired agent', async () => {
  const retired = { ...agent, status: 'retired' } as const
  let finish!: (value: OrganizationAgent) => void
  vi.mocked(api.agents.retire).mockReturnValueOnce(
    new Promise((resolve) => {
      finish = resolve
    }),
  )
  const dialog = openDialog('retire')
  const retire = await screen.findByRole<HTMLButtonElement>('button', { name: 'Retire' })
  await fireEvent.click(retire)
  expect(retire.disabled).toBe(true)
  expect(screen.getByRole<HTMLButtonElement>('button', { name: 'Cancel' }).disabled).toBe(true)
  await fireEvent.click(retire)
  expect(api.agents.retire).toHaveBeenCalledExactlyOnceWith('org', 'one')
  finish(retired)
  await waitFor(() => expect(dialog.emitted().updated).toEqual([[retired]]))
})

it('submits the version shown in the confirmation and reports a stale release', async () => {
  const current: OrganizationAgent = {
    ...agent,
    status: 'online',
    client_update: { status: 'available', version: '2.0', reason: null },
    capabilities: { update: { version: 1 } },
  }
  const reason = 'This update is no longer available'
  vi.mocked(api.agents.updateClient).mockRejectedValueOnce({
    isAxiosError: true,
    response: { status: 409, data: { detail: reason } },
  })
  const dialog = openDialog('update-client', current)
  await screen.findByRole('dialog', { name: 'Update the Prisma client to v2.0?' })
  await fireEvent.click(screen.getByRole('button', { name: 'Update' }))
  expect(api.agents.updateClient).toHaveBeenCalledExactlyOnceWith('org', 'one', '2.0')
  await waitFor(() =>
    expect(toast.add).toHaveBeenCalledWith(expect.objectContaining({ detail: reason })),
  )
  expect(dialog.emitted().updated).toBeUndefined()
})

it.each([
  [agent, 'This cannot be undone.'],
  [{ ...agent, status: 'retired' } as const, 'This cannot be undone.'],
  [notPaired, 'Codie was never paired.'],
  [awaitingRePair, 'This cannot be undone.'],
] as const)('confirms deletion of a $0.status agent', async (current, message) => {
  vi.mocked(api.agents.delete).mockResolvedValueOnce(undefined)
  const dialog = openDialog('delete', current)
  expect((await screen.findByRole('dialog', { name: 'Delete Codie?' })).textContent).toContain(
    message,
  )
  await fireEvent.click(screen.getByRole('button', { name: 'Delete' }))
  await waitFor(() => expect(dialog.emitted().deleted).toHaveLength(1))
  expect(api.agents.delete).toHaveBeenCalledExactlyOnceWith('org', 'one')
})
