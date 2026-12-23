import { cleanup, fireEvent, render, screen, within } from '@testing-library/vue'
import { flushPromises } from '@vue/test-utils'
import PrimeVue from 'primevue/config'
import { afterEach, beforeEach, expect, it, vi } from 'vitest'
import AgentMemory from '@/components/agents/AgentMemory.vue'
import { api } from '@/lib/api'
import type { AgentMemory as Memory, OrganizationAgent } from '@/lib/api/agents/interfaces'
import { orbie } from '@/stories/agents/fixtures'

const agent = { ...orbie, harness: 'new harness', capabilities: { memory: { version: 1 } } }
let memory: Memory

beforeEach(() => {
  memory = {
    bucket: 'checkpoints',
    schedule: 'daily',
    pending: false,
    error: null,
    checkpoints: [],
  }
  vi.spyOn(api.agents, 'getMemory').mockImplementation(async () => ({ ...memory }))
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

function renderMemory(changes: Partial<OrganizationAgent> = {}) {
  return render(AgentMemory, {
    props: { agent: { ...agent, ...changes } },
    global: {
      plugins: [[PrimeVue, { unstyled: true }]],
      directives: { tooltip: {} },
      stubs: { UiPageLoader: true, RouterLink: { template: '<a><slot /></a>' } },
    },
  })
}

it('persists the schedule and can turn backup off before the first checkpoint', async () => {
  const configure = vi
    .spyOn(api.agents, 'setBackup')
    .mockImplementation(async (_, __, schedule) => {
      memory.schedule = schedule
    })
  renderMemory()
  await screen.findByText('No checkpoints yet.')
  await fireEvent.click(screen.getByRole('combobox', { name: 'Backup schedule' }))
  await fireEvent.mouseDown(await screen.findByRole('option', { name: 'Weekly' }))
  await flushPromises()
  expect(configure).toHaveBeenCalledWith(agent.organization_id, agent.id, 'weekly')
  await fireEvent.click(screen.getByRole('switch', { name: 'Back up memory' }))
  await screen.findByText('Memory backup is off. Turn on Back up memory to take checkpoints.')
  expect(screen.queryByRole('combobox')).toBeNull()
})

const checkpoint = {
  id: 'selected',
  harness: 'old harness',
  possibly_incompatible: true,
  taken_at: '2026-03-14T20:01:00Z',
  size: 20,
}

it('requires a separate confirmation for the selected checkpoint from another harness', async () => {
  memory.checkpoints = [{ ...checkpoint, id: 'newest', possibly_incompatible: false }, checkpoint]
  const restore = vi.spyOn(api.agents, 'restoreCheckpoint').mockResolvedValue()
  renderMemory()
  const row = await screen.findByRole('row', { name: /May not fit/ })
  await fireEvent.click(within(row).getByRole('button', { name: 'Restore' }))
  await fireEvent.click(
    within(await screen.findByRole('dialog', { name: 'Restore checkpoint?' })).getByText('Restore'),
  )
  expect(restore).not.toHaveBeenCalled()
  const second = within(
    await screen.findByRole('dialog', { name: 'Restore memory from a different harness?' }),
  )
  expect(
    second.getByText('This checkpoint was taken with old harness. It may not fit new harness.'),
  ).toBeTruthy()
  await fireEvent.click(second.getByText('Restore'))
  expect(restore).toHaveBeenCalledExactlyOnceWith(
    agent.organization_id,
    agent.id,
    checkpoint.id,
    'new harness',
  )
})

it.each(['retired', 'not_paired', 'unsupported', 'offline', 'bucket_unavailable'] as const)(
  'protects checkpoint actions when %s',
  async (state) => {
    memory.checkpoints = [checkpoint]
    if (state === 'bucket_unavailable') memory.error = state
    renderMemory(
      state === 'unsupported'
        ? { capabilities: {} }
        : state === 'bucket_unavailable'
          ? {}
          : { status: state },
    )
    await screen.findByText(/May not fit/)
    const restore = screen.queryByRole<HTMLButtonElement>('button', { name: 'Restore' })
    if (state === 'offline' || state === 'bucket_unavailable') expect(restore?.disabled).toBe(true)
    else expect(restore).toBeNull()
    if (state === 'unsupported') expect(screen.queryByRole('switch')).toBeNull()
    if (state === 'retired')
      expect(screen.getByRole<HTMLInputElement>('switch').disabled).toBe(true)
  },
)

it('retries a failed backup and keeps the existing checkpoints', async () => {
  memory.checkpoints = [checkpoint]
  memory.error = 'backup_failed'
  const retry = vi.spyOn(api.agents, 'retryBackup').mockImplementation(async () => {
    memory.error = null
    memory.pending = true
  })
  renderMemory()
  await fireEvent.click(await screen.findByRole('button', { name: 'Retry backup' }))
  await flushPromises()
  expect(retry).toHaveBeenCalledExactlyOnceWith(agent.organization_id, agent.id)
  expect(screen.queryByRole('button', { name: 'Retry backup' })).toBeNull()
  expect(screen.getByRole('row', { name: /May not fit/ })).toBeTruthy()
})

it('puts the switch back and keeps the error when turning backup off fails', async () => {
  vi.spyOn(api.agents, 'setBackup').mockRejectedValue(new Error('Bucket refused the change'))
  const { rerender } = renderMemory()
  const toggle = await screen.findByRole<HTMLInputElement>('switch', { name: 'Back up memory' })
  await fireEvent.click(toggle)
  await flushPromises()
  expect(screen.getByRole<HTMLInputElement>('switch', { name: 'Back up memory' }).checked).toBe(
    true,
  )
  await rerender({ agent: { ...agent } })
  await flushPromises()
  expect(screen.getByText('Bucket refused the change')).toBeTruthy()
})

it('puts the schedule back and keeps the error when changing it fails', async () => {
  const configure = vi
    .spyOn(api.agents, 'setBackup')
    .mockRejectedValueOnce(new Error('Bucket refused the change'))
    .mockResolvedValue()
  const { rerender } = renderMemory()
  await fireEvent.click(await screen.findByRole('combobox', { name: 'Backup schedule' }))
  await fireEvent.mouseDown(await screen.findByRole('option', { name: 'Weekly' }))
  await flushPromises()
  const schedule = screen.getByRole('combobox', { name: 'Backup schedule' })
  expect(schedule.textContent).toBe('Daily')
  await rerender({ agent: { ...agent } })
  await flushPromises()
  expect(screen.getByText('Bucket refused the change')).toBeTruthy()
  await fireEvent.click(screen.getByRole('switch', { name: 'Back up memory' }))
  await flushPromises()
  expect(configure).toHaveBeenLastCalledWith(agent.organization_id, agent.id, null)
  expect(screen.queryByText('Bucket refused the change')).toBeNull()
})

it('keeps the Restore dialog open with the error when the restore fails', async () => {
  memory.checkpoints = [{ ...checkpoint, possibly_incompatible: false }]
  vi.spyOn(api.agents, 'restoreCheckpoint').mockRejectedValue(new Error('Agent did not answer'))
  const { rerender } = renderMemory()
  await fireEvent.click(await screen.findByRole('button', { name: 'Restore' }))
  const dialog = await screen.findByRole('dialog', { name: 'Restore checkpoint?' })
  await fireEvent.click(within(dialog).getByText('Restore'))
  await flushPromises()
  await rerender({ agent: { ...agent } })
  await flushPromises()
  const open = within(screen.getByRole('dialog', { name: 'Restore checkpoint?' }))
  expect(open.getByText('Agent did not answer')).toBeTruthy()
})
