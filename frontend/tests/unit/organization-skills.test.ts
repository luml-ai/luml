import { cleanup, fireEvent, render, screen, within } from '@testing-library/vue'
import { createPinia } from 'pinia'
import PrimeVue from 'primevue/config'
import ConfirmationService from 'primevue/confirmationservice'
import ToastService from 'primevue/toastservice'
import Tooltip from 'primevue/tooltip'
import { afterEach, beforeEach, describe, expect, it, vi } from 'vitest'
import { defineComponent, h, type Component } from 'vue'
import { createMemoryHistory, createRouter } from 'vue-router'
import OrganizationLimits from '@/components/organizations/OrganizationLimits.vue'
import OrganizationSkills from '@/components/organizations/OrganizationSkills.vue'
import OrganizationTabs from '@/components/organizations/OrganizationTabs.vue'
import SkillSettingsDialog from '@/components/skills/SkillSettingsDialog.vue'
import VersionSettingsDialog from '@/components/skills/VersionSettingsDialog.vue'
import { api } from '@/lib/api'
import { PermissionEnum } from '@/lib/api/api.interfaces'
import type { Skill, SkillVersion } from '@/lib/api/organization-skills/interfaces'
import { sceneData } from '@/stories/organization/fixtures'
import {
  ORGANIZATION_ID,
  sceneAgents,
  sceneSkills,
  skillAgent,
  type SkillRecord,
} from '@/stories/skills/fixtures'
import { manyAgents } from '@/stories/agents/fixtures'
import { useOrganizationStore } from '@/stores/organization'

const roster = sceneAgents({ page: 'skills', retiredLumen: true })
const agents = [
  ...roster,
  { ...manyAgents[2]!, organization_id: ORGANIZATION_ID, capabilities: { skills: { version: 1 } } },
  { ...manyAgents[3]!, organization_id: ORGANIZATION_ID, capabilities: {} },
]
const review = sceneSkills({ page: 'skills', retiredLumen: true }, roster)[0]!

function skillOf(record: SkillRecord): Skill {
  return {
    ...record.skill,
    total_versions: record.versions.length,
    latest_version: 4,
    agents: record.agents.flatMap((entry) => skillAgent(record, entry, agents) ?? []),
  }
}
const skill = skillOf(review)
const versions: SkillVersion[] = review.versions.map((version) => ({
  ...version,
  used_by: skill.agents.filter((agent) => agent.version_id === version.id),
}))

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

function show(
  component: Component,
  props: Record<string, unknown> = {},
  pinia = createPinia(),
  stubs: Record<string, Component> = {},
) {
  const router = createRouter({
    history: createMemoryHistory(),
    routes: [{ path: '/:pathMatch(.*)*', name: 'any', component: { render: () => null } }],
  })
  for (const name of ['organization-skill', 'organization-buckets', 'organization-skills']) {
    router.addRoute({
      path: `/${name}/:id?/:organizationId?/:skillId?`,
      name,
      component: { render: () => null },
    })
  }
  return render(component, {
    props,
    global: {
      plugins: [pinia, router, [PrimeVue, { unstyled: true }], ToastService, ConfirmationService],
      directives: { tooltip: Tooltip },
      stubs: { UiPageLoader: true, ...stubs },
    },
  })
}

async function openAgentOptions(): Promise<void> {
  await screen.findByRole('dialog')
  await fireEvent.click(document.querySelector('[data-pc-name="multiselect"]')!)
}

describe('Skill settings', () => {
  const props = { organizationId: ORGANIZATION_ID, skill, versions, agents }

  it('offers active agents that declared skills and never a retired one', async () => {
    show(SkillSettingsDialog, props)
    await openAgentOptions()
    const names = screen.getAllByRole('option').map((option) => option.textContent)
    expect(names.some((name) => name?.includes('Orbie'))).toBe(true)
    expect(names.some((name) => name?.includes('Glimmer'))).toBe(true)
    expect(names.some((name) => name?.includes('Lumen'))).toBe(false)
    expect(names.some((name) => name?.includes('Pixel'))).toBe(false)
  })

  it('warns about an agent taken out and saves the rest with a default for a new one', async () => {
    const update = vi.spyOn(api.organizationSkills, 'update').mockResolvedValue(skill)
    show(SkillSettingsDialog, props)
    await openAgentOptions()
    await fireEvent.click(screen.getByRole('option', { name: /Orbie/ }))
    await fireEvent.click(screen.getByRole('option', { name: /Glimmer/ }))
    expect(await screen.findByText('Orbie has feature-review.')).toBeTruthy()
    expect(screen.getByText('Once saved, Orbie loses it.')).toBeTruthy()
    await fireEvent.click(screen.getByRole('button', { name: 'Save changes' }))
    await vi.waitFor(() => expect(update).toHaveBeenCalled())
    const codie = agents[2]!
    expect(update.mock.calls[0]![2]).toEqual({
      agents: [
        { agent_id: codie.id, stage_id: 'review-staging' },
        { agent_id: manyAgents[2]!.id, stage_id: 'review-production' },
      ],
    })
  })
})

describe('Version settings', () => {
  const scope = { organizationId: ORGANIZATION_ID }
  const base = { scope, versions, stages: skill.stages }

  it('keeps Delete version off while an agent is pinned to it and says who', async () => {
    show(VersionSettingsDialog, { ...base, version: versions[1] })
    expect(await screen.findByText(/Orbie uses v3\./)).toBeTruthy()
    expect(screen.getByRole<HTMLButtonElement>('button', { name: 'Delete version' }).disabled).toBe(
      true,
    )
  })

  it('lets a version only followed by a stage be deleted', async () => {
    show(VersionSettingsDialog, { ...base, version: versions[0] })
    await screen.findByRole('dialog')
    expect(screen.getByRole<HTMLButtonElement>('button', { name: 'Delete version' }).disabled).toBe(
      false,
    )
  })

  it('says which version a moved stage leaves and saves the stage', async () => {
    const update = vi.spyOn(api.organizationSkills, 'updateVersion').mockResolvedValue(versions[2]!)
    show(VersionSettingsDialog, { ...base, version: versions[2] })
    await fireEvent.click(await screen.findByRole('combobox', { name: 'Stage' }))
    await fireEvent.mouseDown(await screen.findByRole('option', { name: 'Staging' }))
    expect(await screen.findByText('Staging is on v4.')).toBeTruthy()
    expect(screen.getByText('Once saved, v4 leaves Staging.')).toBeTruthy()
    await fireEvent.click(screen.getByRole('button', { name: 'Save changes' }))
    await vi.waitFor(() =>
      expect(update).toHaveBeenCalledWith(scope, 'feature-review', 'sv2', {
        stage_id: 'review-staging',
      }),
    )
  })
})

describe('Skills tab', () => {
  function organizationPinia(bucketId: string | null, skillPermissions: PermissionEnum[]) {
    const { organization, details } = sceneData({})
    organization.permissions = { ...organization.permissions, skill: skillPermissions }
    const pinia = createPinia()
    const store = useOrganizationStore(pinia)
    store.availableOrganizations = [organization]
    store.setCurrentOrganizationId(organization.id)
    store.organizationDetails = { ...details, skills_bucket_secret_id: bucketId }
    return pinia
  }

  function mockLists(skills: Skill[], buckets: number) {
    const { bucket } = sceneData({})
    vi.spyOn(api.organizationSkills, 'list').mockResolvedValue(skills)
    vi.spyOn(api.agents, 'list').mockResolvedValue(agents)
    vi.spyOn(api.bucketSecrets, 'getBucketSecretsList').mockResolvedValue(
      Array.from({ length: buckets }, () => bucket),
    )
  }

  it('shows the tab to those who may list skills only', () => {
    show(OrganizationTabs, {}, organizationPinia(null, [PermissionEnum.list]))
    expect(screen.getByText('Skills')).toBeTruthy()
    cleanup()
    show(OrganizationTabs, {}, organizationPinia(null, []))
    expect(screen.queryByText('Skills')).toBeNull()
  })

  it('asks for the bucket before anything else and stores the one chosen', async () => {
    mockLists([], 1)
    const setBucket = vi.spyOn(api.organizationSkills, 'setBucket').mockResolvedValue()
    const pinia = organizationPinia(null, [PermissionEnum.list])
    show(OrganizationSkills, {}, pinia)
    await screen.findByText('Choose a bucket for skills')
    expect(screen.queryByRole('button', { name: /Add skill/ })).toBeNull()
    await fireEvent.click(screen.getByRole('combobox', { name: 'Bucket for skills' }))
    await fireEvent.mouseDown(await screen.findByRole('option', { name: 'luml-artifacts-eu' }))
    await fireEvent.click(screen.getByRole('button', { name: 'Use bucket' }))
    await screen.findByText('No skills yet')
    expect(setBucket).toHaveBeenCalledWith(expect.any(String), 'eu-bucket')
  })

  it('sends to Buckets when the organization has no bucket', async () => {
    mockLists([], 0)
    show(OrganizationSkills, {}, organizationPinia(null, [PermissionEnum.list]))
    expect(await screen.findByText('Connect a bucket first')).toBeTruthy()
    expect(screen.getByRole('button', { name: 'Go to Buckets' })).toBeTruthy()
  })

  it.each([
    { action: 'Add skill', confirm: 'Finish upload', used: 43 },
    { action: 'Skill settings', confirm: 'Delete skill', used: 38 },
  ])('updates the displayed artifact usage after $confirm', async ({ action, confirm, used }) => {
    mockLists([skill], 1)
    vi.spyOn(api.organizationSkills, 'listVersions').mockResolvedValue(versions)
    const pinia = organizationPinia('eu-bucket', [PermissionEnum.list])
    const store = useOrganizationStore(pinia)
    vi.spyOn(api, 'getOrganization').mockResolvedValue({
      ...store.organizationDetails!,
      total_artifacts: used,
      usage_limits: store.usageLimits.map((row) =>
        row.name === 'artifacts' ? { ...row, used } : row,
      ),
    })
    const page = defineComponent(() => () => [
      h(OrganizationLimits, { rows: store.usageLimits }),
      h(OrganizationSkills),
    ])
    show(page, {}, pinia, {
      AddSkillDialog: { template: `<button @click="$emit('added')">Finish upload</button>` },
      SkillSettingsDialog: { template: `<button @click="$emit('deleted')">Delete skill</button>` },
    })

    expect(screen.getByText('42/1000')).toBeTruthy()
    await fireEvent.click(await screen.findByRole('button', { name: action }))
    await fireEvent.click(await screen.findByRole('button', { name: confirm }))
    expect(await screen.findByText(`${used}/1000`)).toBeTruthy()
  })

  it('lists the skills with their agents and filters them by the search', async () => {
    mockLists(sceneSkills({ page: 'skills' }, roster).map(skillOf), 1)
    show(OrganizationSkills, {}, organizationPinia('eu-bucket', [PermissionEnum.list]))
    await screen.findByRole('heading', { name: 'Skills (3)' })
    await fireEvent.update(screen.getByRole('textbox', { name: 'Search skills' }), 'sql')
    expect(screen.queryByRole('link', { name: 'feature-review' })).toBeNull()
    expect(screen.getByRole('link', { name: 'sql-style' })).toBeTruthy()
  })
})
