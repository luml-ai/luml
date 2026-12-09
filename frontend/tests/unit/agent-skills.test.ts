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
import type { AgentPermission, AgentStatusValue } from '@/lib/api/agents/interfaces'
import type { AgentSkill } from '@/lib/api/organization-skills/interfaces'
import { allAgentPermissions, orbie } from '@/stories/agents/fixtures'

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
const notes: AgentSkill = {
  ...pinned,
  skill_id: 'churn-notes',
  name: 'churn-feature-notes',
  version_id: 'cn2',
  version: 2,
}
const skills = { skills: { version: 1 } }
const withoutOwn = allAgentPermissions.filter((permission) => permission !== 'own_skills')

beforeEach(() => {
  vi.spyOn(api.organizationSkills, 'listAgentSkills').mockResolvedValue([pinned, following])
  vi.spyOn(api.organizationSkills, 'listOwnSkills').mockResolvedValue([notes])
})

afterEach(() => {
  cleanup()
  vi.restoreAllMocks()
})

function showSkills(
  organizationAdmin: boolean,
  status: AgentStatusValue = 'online',
  capabilities: Record<string, { version: number }> = skills,
  permissions: AgentPermission[] = allAgentPermissions,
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
      {
        path: '/o/:organizationId/:agentId/:skillId/:versionId',
        name: 'agent-own-skill-version',
        component: { render: () => null },
      },
    ],
  })
  const host = defineComponent(() => () => [
    h(AgentSkills, {
      agent: { ...orbie, status, capabilities, permissions },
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

it('lets an organization admin change and take away skills and reads a followed stage', async () => {
  showSkills(true)
  await screen.findByRole('heading', { name: 'Organization skills (2)' })
  const row = screen.getByRole('row', { name: /forecast-backtesting/ })
  expect(within(row).getByText('Production')).toBeTruthy()
  expect(within(row).getByText('now v2')).toBeTruthy()
  expect(within(screen.getByRole('row', { name: /feature-review/ })).getByText('v3')).toBeTruthy()
  expect(screen.getByRole('link', { name: 'feature-review' })).toBeTruthy()
  const organization = screen.getByRole('table', { name: 'Organization skills' })
  expect(within(organization).getAllByRole('button', { name: 'Skill version' })).toHaveLength(2)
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

it('locks the organization block for a manager who is not an organization admin', async () => {
  showSkills(false, 'online', skills, ['role', 'memory', 'own_skills', 'pair'])
  await screen.findByText('Set by organization admins')
  const organization = screen.getByRole('table', { name: 'Organization skills' })
  expect(within(organization).queryByRole('button', { name: 'Skill version' })).toBeNull()
  expect(screen.queryByRole('link', { name: 'feature-review' })).toBeNull()
  expect(screen.getAllByRole('button', { name: 'Add skill' })).toHaveLength(1)
  const own = screen.getByRole('table', { name: 'Own skills' })
  expect(within(own).getByRole('button', { name: 'Skill version' })).toBeTruthy()
  expect(within(own).getByRole('button', { name: 'Delete' })).toBeTruthy()
})

it('lists own skills with the version and a link to it', async () => {
  showSkills(true)
  await screen.findByRole('heading', { name: 'Own skills (1)' })
  const row = screen.getByRole('row', { name: /churn-feature-notes/ })
  expect(within(row).getByText('v2')).toBeTruthy()
  expect(screen.getByRole('link', { name: 'churn-feature-notes' }).getAttribute('href')).toBe(
    `/o/acme/${orbie.id}/churn-notes/cn2`,
  )
  expect(screen.getAllByRole('button', { name: 'Add skill' })).toHaveLength(2)
})

it('keeps own skills read-only without the own_skills right', async () => {
  showSkills(true, 'online', skills, withoutOwn)
  await screen.findByRole('heading', { name: 'Own skills (1)' })
  const own = screen.getByRole('table', { name: 'Own skills' })
  expect(within(own).queryByRole('button', { name: 'Delete' })).toBeNull()
  expect(within(own).queryByRole('button', { name: 'Skill version' })).toBeNull()
  expect(screen.getAllByRole('button', { name: 'Add skill' })).toHaveLength(1)
  expect(screen.getByRole('link', { name: 'churn-feature-notes' })).toBeTruthy()
})

it('deletes an own skill after the confirm', async () => {
  const remove = vi.spyOn(api.organizationSkills, 'delete').mockResolvedValue()
  showSkills(true)
  await screen.findByRole('heading', { name: 'Own skills (1)' })
  await fireEvent.click(screen.getByRole('button', { name: 'Delete' }))
  const dialog = (await screen.findByText('Delete churn-feature-notes?')).closest(
    '[role="alertdialog"], [role="dialog"]',
  )!
  await fireEvent.click(within(dialog as HTMLElement).getByRole('button', { name: 'Delete' }))
  await vi.waitFor(() =>
    expect(remove).toHaveBeenCalledWith(
      { organizationId: 'acme', agentId: orbie.id },
      'churn-notes',
    ),
  )
})

it('keeps a retired agent read-only', async () => {
  showSkills(true, 'retired')
  await screen.findByRole('heading', { name: 'Organization skills (2)' })
  expect(screen.queryByRole('button', { name: 'Add skill' })).toBeNull()
  expect(screen.queryByRole('button', { name: /Remove from/ })).toBeNull()
  expect(screen.queryByRole('button', { name: 'Delete' })).toBeNull()
  expect(screen.queryByText('Set by organization admins')).toBeNull()
})

it('says so in one line when the client did not declare skills', async () => {
  showSkills(true, 'online', {})
  expect(await screen.findByText('The client of Orbie does not support skills.')).toBeTruthy()
  expect(api.organizationSkills.listAgentSkills).not.toHaveBeenCalled()
})
