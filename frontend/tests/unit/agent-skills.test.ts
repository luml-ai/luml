import { cleanup, fireEvent, render, screen, within } from '@testing-library/vue'
import PrimeVue from 'primevue/config'
import ConfirmationService from 'primevue/confirmationservice'
import ConfirmDialog from 'primevue/confirmdialog'
import ToastService from 'primevue/toastservice'
import Tooltip from 'primevue/tooltip'
import { afterEach, beforeEach, expect, it, vi } from 'vitest'
import { defineComponent, h } from 'vue'
import { createMemoryHistory, createRouter } from 'vue-router'
import AgentSkills from '@/components/agents/AgentSkills.vue'
import { api } from '@/lib/api'
import type { AgentStatusValue } from '@/lib/api/agents/interfaces'
import type { AgentSkill } from '@/lib/api/organization-skills/interfaces'
import { orbie } from '@/stories/agents/fixtures'

const pinned: AgentSkill = {
  skill_id: 'feature-review',
  name: 'feature-review',
  description: 'Review a feature table',
  stage_id: null,
  stage_name: null,
  version_id: 'sv3',
  version: 3,
  created_at: '2026-11-05T12:00:00Z',
}
const following: AgentSkill = {
  ...pinned,
  skill_id: 'forecast-backtesting',
  name: 'forecast-backtesting',
  stage_id: 'production',
  stage_name: 'Production',
  version_id: 'fb2',
  version: 2,
}
const skills = { skills: { version: 1 } }

beforeEach(() => {
  vi.spyOn(api.organizationSkills, 'listAgentSkills').mockResolvedValue([pinned, following])
})

afterEach(() => {
  cleanup()
  vi.restoreAllMocks()
})

function showSkills(
  organizationAdmin: boolean,
  status: AgentStatusValue = 'online',
  capabilities: Record<string, { version: number }> = skills,
) {
  const router = createRouter({
    history: createMemoryHistory(),
    routes: [
      { path: '/:pathMatch(.*)*', component: { render: () => null } },
      {
        path: '/v/:organizationId/:skillId/:versionId',
        name: 'organization-skill-version',
        component: { render: () => null },
      },
      { path: '/s/:id', name: 'organization-skills', component: { render: () => null } },
    ],
  })
  const host = defineComponent(() => () => [
    h(AgentSkills, { agent: { ...orbie, status, capabilities }, organizationAdmin }),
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

it('lets an organization admin change and take away skills and reads a followed stage', async () => {
  showSkills(true)
  await screen.findByRole('heading', { name: 'Organization skills (2)' })
  const row = screen.getByRole('row', { name: /forecast-backtesting/ })
  expect(within(row).getByText('Production')).toBeTruthy()
  expect(within(row).getByText('now v2')).toBeTruthy()
  expect(within(screen.getByRole('row', { name: /feature-review/ })).getByText('v3')).toBeTruthy()
  expect(screen.getByRole('link', { name: 'feature-review' })).toBeTruthy()
  expect(screen.getByRole('button', { name: 'Add skill' })).toBeTruthy()
  expect(screen.getAllByRole('button', { name: 'Skill version' })).toHaveLength(2)
})

it('takes a skill away after the confirm', async () => {
  const take = vi.spyOn(api.organizationSkills, 'takeAgentSkill').mockResolvedValue()
  showSkills(true)
  await screen.findByRole('heading', { name: 'Organization skills (2)' })
  await fireEvent.click(screen.getAllByRole('button', { name: 'Remove from Orbie' })[0]!)
  await screen.findByText('Remove feature-review from Orbie?')
  await fireEvent.click(screen.getByRole('button', { name: 'Remove' }))
  await vi.waitFor(() => expect(take).toHaveBeenCalledWith('acme', orbie.id, 'feature-review'))
})

it('shows the block read-only to a manager who is not an organization admin', async () => {
  showSkills(false)
  await screen.findByText('Set by organization admins')
  expect(screen.queryByRole('button', { name: 'Add skill' })).toBeNull()
  expect(screen.queryByRole('button', { name: 'Skill version' })).toBeNull()
  expect(screen.queryByRole('link', { name: 'feature-review' })).toBeNull()
})

it('keeps a retired agent read-only', async () => {
  showSkills(true, 'retired')
  await screen.findByRole('heading', { name: 'Organization skills (2)' })
  expect(screen.queryByRole('button', { name: 'Add skill' })).toBeNull()
  expect(screen.queryByRole('button', { name: /Remove from/ })).toBeNull()
  expect(screen.queryByText('Set by organization admins')).toBeNull()
})

it('says so in one line when the client did not declare skills', async () => {
  showSkills(true, 'online', {})
  expect(await screen.findByText('The client of Orbie does not support skills.')).toBeTruthy()
  expect(api.organizationSkills.listAgentSkills).not.toHaveBeenCalled()
})
