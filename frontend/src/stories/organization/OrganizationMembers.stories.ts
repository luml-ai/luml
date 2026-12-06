import type { Meta, StoryObj } from '@storybook/vue3-vite'
import OrganizationScene from './OrganizationScene.vue'

const meta = {
  title: 'OrganizationMembers/OrganizationMembers',
  component: OrganizationScene,
  args: { scene: { narrow: true } },
} satisfies Meta<typeof OrganizationScene>
export default meta
type Story = StoryObj<typeof meta>

export const AsOwner: Story = { name: 'AsOwner' }
export const AgentLimitReached: Story = {
  name: 'AgentLimitReached',
  args: { scene: { narrow: true, atLimit: true } },
}
export const NoBucket: Story = {
  name: 'NoBucket',
  args: { scene: { narrow: true, noBucket: true } },
}
