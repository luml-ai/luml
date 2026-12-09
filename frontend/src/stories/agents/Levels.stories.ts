import type { Meta, StoryObj } from '@storybook/vue3-vite'
import { userEvent, within } from 'storybook/test'
import OrganizationScene from '../organization/OrganizationScene.vue'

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
