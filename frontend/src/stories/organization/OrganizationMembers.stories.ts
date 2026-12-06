import type { Meta, StoryObj } from '@storybook/vue3-vite'
import MembersScene from './MembersScene.vue'

const meta = {
  title: 'OrganizationMembers/OrganizationMembers',
  component: MembersScene,
  args: { scene: { narrow: true } },
} satisfies Meta<typeof MembersScene>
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
