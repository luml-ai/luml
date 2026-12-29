import type { Meta, StoryObj } from '@storybook/vue3-vite'
import { userEvent, within } from 'storybook/test'
import OrganizationScene from '../organization/OrganizationScene.vue'
import SkillsScene from '../skills/SkillsScene.vue'
import type { SkillsScene as Scene } from '../skills/fixtures'
import { page } from '../skills/play'
import SecretsScene from '../secrets/SecretsScene.vue'
import type { SecretsScene as SecretsSceneArgs } from '../secrets/fixtures'
import { openProfileSecrets } from '../secrets/play'

const meta = {
  title: 'AgentProfilePage/Levels',
  component: OrganizationScene,
  args: { scene: { profile: 'online', level: 'orbit' } },
  play: async ({ canvasElement }) => {
    await within(canvasElement).findByRole('heading', { name: 'Setup' })
  },
} satisfies Meta<typeof OrganizationScene>
export default meta
type Story = StoryObj<typeof meta>

export const OrbitOverview: Story = { name: 'OrbitOverview' }
export const OrbitOrbits: Story = {
  name: 'OrbitOrbits',
  play: async ({ canvasElement }) => {
    const view = within(canvasElement)
    await userEvent.click(await view.findByRole('tab', { name: 'Orbits' }))
    await view.findByRole('row', { name: /Churn prediction/ })
  },
}
export const OrbitAdminOverview: Story = {
  name: 'OrbitAdminOverview',
  args: {
    scene: { profile: 'online', level: 'orbit', viewer: 'orbit-admin', clientUpdate: 'available' },
  },
}
export const UserOverview: Story = {
  name: 'UserOverview',
  args: { scene: { profile: 'online', level: 'personal', viewer: 'user' } },
}

const skillsScene = (scene: Omit<Scene, 'page'>) => () => ({
  components: { SkillsScene },
  setup: () => ({ scene: { ...scene, page: 'profile' } }),
  template: '<SkillsScene :scene="scene" />',
})

async function openSkills(canvas: HTMLElement): Promise<void> {
  await userEvent.click(await within(canvas).findByRole('tab', { name: 'Skills' }))
  await within(canvas).findByRole('heading', { name: 'Own skills (1)' })
}

export const OrbitSkills: Story = {
  name: 'OrbitSkills',
  render: skillsScene({ level: 'orbit' }),
  play: async ({ canvasElement }) => openSkills(canvasElement),
}
export const OrbitAdminSkills: Story = {
  name: 'OrbitAdminSkills',
  render: skillsScene({ level: 'orbit', viewer: 'orbit-admin' }),
  play: async ({ canvasElement }) => {
    await openSkills(canvasElement)
    await within(canvasElement).findByText('Set by organization admins')
  },
}
export const OrbitAdminAddSkill: Story = {
  name: 'OrbitAdminAddSkill',
  render: skillsScene({ level: 'orbit', viewer: 'orbit-admin' }),
  play: async ({ canvasElement }) => {
    await openSkills(canvasElement)
    await userEvent.click(within(canvasElement).getByRole('button', { name: 'Add skill' }))
    await page(canvasElement).findByText('Accepts .luml skill artifacts')
  },
}
export const UserSkills: Story = {
  name: 'UserSkills',
  render: skillsScene({ level: 'personal', viewer: 'user' }),
  play: async ({ canvasElement }) => {
    await openSkills(canvasElement)
    await within(canvasElement).findByText('Set by organization admins')
  },
}

const secretsScene = (scene: Omit<SecretsSceneArgs, 'page'>) => () => ({
  components: { SecretsScene },
  setup: () => ({ scene: { ...scene, page: 'profile' } }),
  template: '<SecretsScene :scene="scene" />',
})

export const OrbitAdminSecrets: Story = {
  name: 'OrbitAdminSecrets',
  render: secretsScene({ level: 'orbit', viewer: 'orbit-admin' }),
  play: async ({ canvasElement }) => {
    await openProfileSecrets(canvasElement)
    await within(canvasElement).findByText('Set by organization admins')
  },
}
export const UserSecrets: Story = {
  name: 'UserSecrets',
  render: secretsScene({ level: 'personal', viewer: 'user' }),
  play: async ({ canvasElement }) => {
    await openProfileSecrets(canvasElement)
    await within(canvasElement).findByText('Set by organization admins')
  },
}
export const AdminPersonalSecrets: Story = {
  name: 'AdminPersonalSecrets',
  render: secretsScene({ level: 'personal' }),
  play: async ({ canvasElement }) => {
    await openProfileSecrets(canvasElement)
    await within(canvasElement).findByText('Added by Priya Nair. Only the names are shown.')
  },
}
