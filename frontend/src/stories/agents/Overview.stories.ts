import type { Meta, StoryObj } from '@storybook/vue3-vite'
import { userEvent, within } from 'storybook/test'
import OrganizationScene from '../organization/OrganizationScene.vue'

const meta = {
  title: 'AgentProfilePage/Overview',
  component: OrganizationScene,
  args: { scene: { profile: 'online' } },
  play: async ({ canvasElement }) => {
    await within(canvasElement).findByRole('heading', { name: 'Setup' })
  },
} satisfies Meta<typeof OrganizationScene>
export default meta
type Story = StoryObj<typeof meta>

export const Overview: Story = { name: 'Overview' }
export const Offline: Story = { name: 'Offline', args: { scene: { profile: 'offline' } } }
export const Retired: Story = { name: 'Retired', args: { scene: { profile: 'retired' } } }
export const NewAgent: Story = { name: 'NewAgent', args: { scene: { profile: 'new' } } }
export const NotPaired: Story = { name: 'NotPaired', args: { scene: { profile: 'not_paired' } } }
export const ContinuePairing: Story = {
  ...NotPaired,
  name: 'ContinuePairing',
  play: async ({ canvasElement }) => {
    await userEvent.click(
      await within(canvasElement).findByRole('button', { name: 'Continue pairing' }),
    )
    await within(canvasElement.ownerDocument.body).findByRole('dialog', { name: 'Pair agent' })
  },
}
