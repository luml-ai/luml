import { cleanup, fireEvent, render, screen, waitFor, within } from '@testing-library/vue'
import PrimeVue from 'primevue/config'
import { afterEach, beforeEach, expect, it, vi } from 'vitest'
import AgentOrbits from '@/components/agents/AgentOrbits.vue'
import { api } from '@/lib/api'
import type { AgentOrbit, AgentStatusValue } from '@/lib/api/agents/interfaces'
import { orbie } from '@/stories/agents/fixtures'

const churn = { id: 'churn', name: 'Churn prediction', added_at: '2026-11-02T12:00:00Z' }
const fraud = { id: 'fraud', name: 'Fraud detection', added_at: '2026-11-03T12:00:00Z' }
const pricing = { id: 'pricing', name: 'Pricing models', added_at: '2026-11-04T12:00:00Z' }
let memberships: AgentOrbit[]

beforeEach(() => {
  memberships = [churn]
  vi.spyOn(api.agents, 'listOrbits').mockImplementation(async () => [...memberships])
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

function showOrbits(
  manageableOrbits = [churn, fraud, pricing],
  organizationAdmin = true,
  status: AgentStatusValue = 'offline',
) {
  return render(AgentOrbits, {
    props: { agent: { ...orbie, status }, manageableOrbits, organizationAdmin },
    global: {
      plugins: [[PrimeVue, { unstyled: true }]],
      stubs: { UiPageLoader: true, RouterLink: { template: '<a><slot /></a>' } },
    },
  })
}

it('keeps added orbits and retries only the unfinished selections after a partial failure', async () => {
  const add = vi
    .spyOn(api.agents, 'addToOrbit')
    .mockImplementationOnce(async () => {
      memberships.push(fraud)
    })
    .mockRejectedValueOnce(new Error('Pricing temporarily unavailable'))
    .mockImplementationOnce(async () => {
      memberships.push(pricing)
    })
  showOrbits()
  await fireEvent.click(await screen.findByRole('button', { name: 'Add to orbit' }))
  const dialog = within(await screen.findByRole('dialog', { name: 'Add to orbit' }))
  const submit = dialog.getByRole<HTMLButtonElement>('button', { name: 'Add' })
  expect(submit.disabled).toBe(true)
  await fireEvent.click(dialog.getByText('Select orbits'))
  expect(screen.queryByRole('option', { name: churn.name })).toBeNull()
  await fireEvent.click(await screen.findByRole('option', { name: fraud.name }))
  await fireEvent.click(screen.getByRole('option', { name: pricing.name }))
  await fireEvent.click(submit)
  expect((await dialog.findByRole('alert')).textContent).toBe('Pricing temporarily unavailable')
  expect(await screen.findByRole('row', { name: /Fraud detection/ })).toBeTruthy()
  await fireEvent.click(submit)
  await screen.findByRole('heading', { name: 'Orbits (3)' })
  expect(add.mock.calls.map((args) => args[2])).toEqual(['fraud', 'pricing', 'pricing'])
  expect(screen.queryByRole('dialog')).toBeNull()
})

it('limits an orbit admin to managed orbits and confirms removal from the selected orbit', async () => {
  memberships.push(fraud)
  const remove = vi.spyOn(api.agents, 'removeFromOrbit').mockImplementation(async () => {
    memberships = memberships.filter((orbit) => orbit.id !== fraud.id)
  })
  showOrbits([fraud, pricing], false)
  await screen.findByRole('heading', { name: 'Orbits (1)' })
  expect(screen.queryByText(churn.name)).toBeNull()
  await fireEvent.click(screen.getByRole('button', { name: 'Remove from orbit' }))
  const dialog = within(
    await screen.findByRole('dialog', { name: 'Remove Orbie from Fraud detection?' }),
  )
  expect(dialog.getByText('Orbie can no longer be assigned tasks in Fraud detection.')).toBeTruthy()
  expect(remove).not.toHaveBeenCalled()
  await fireEvent.click(dialog.getByRole('button', { name: 'Remove' }))
  expect(await screen.findByText('Not in any orbit yet.')).toBeTruthy()
  expect(remove).toHaveBeenCalledExactlyOnceWith(orbie.organization_id, orbie.id, fraud.id)
})

it.each(['retired', 'not_paired'] as const)(
  'shows a read-only list for a %s agent',
  async (status) => {
    memberships = []
    showOrbits([churn], true, status)
    await screen.findByRole('table')
    expect(
      screen.getByText(status === 'retired' ? 'Not in any orbit.' : 'Not in any orbit yet.'),
    ).toBeTruthy()
    expect(screen.queryByRole('button')).toBeNull()
  },
)

it('retries a failed membership load and shows where to find orbits when all are assigned', async () => {
  vi.mocked(api.agents.listOrbits).mockRejectedValueOnce(new Error('Could not read memberships'))
  showOrbits([churn])
  expect((await screen.findByRole('alert')).textContent).toContain('Could not read memberships')
  await fireEvent.click(screen.getByRole('button', { name: 'Retry' }))
  await fireEvent.click(await screen.findByRole('button', { name: 'Add to orbit' }))
  const dialog = within(await screen.findByRole('dialog'))
  await waitFor(() => expect(dialog.getByText('No orbits to add.')).toBeTruthy())
  expect(dialog.getByText('Open Orbits')).toBeTruthy()
  expect(dialog.getByRole<HTMLButtonElement>('button', { name: 'Add' }).disabled).toBe(true)
})
