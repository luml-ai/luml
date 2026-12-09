import type { Meta, StoryObj } from '@storybook/vue3-vite'
import { userEvent, within } from 'storybook/test'
import OrganizationScene from './OrganizationScene.vue'

const meta = {
  title: 'OrganizationPage/Members',
  component: OrganizationScene,
  args: { scene: {} },
} satisfies Meta<typeof OrganizationScene>
export default meta
type Story = StoryObj<typeof meta>

export const Members: Story = {}
export const ManyMembers: Story = { name: 'ManyMembers', args: { scene: { many: true } } }
export const NoBucket: Story = { name: 'NoBucket', args: { scene: { noBucket: true } } }
export const RetiredAgent: Story = { name: 'RetiredAgent', args: { scene: { retired: true } } }
export const RetiredAgentOpen: Story = {
  ...RetiredAgent,
  name: 'RetiredAgentOpen',
  play: async ({ canvasElement }) => {
    await userEvent.click(await within(canvasElement).findByRole('button', { name: 'Retired (1)' }))
  },
}
export const PlanLight: Story = { name: 'PlanLight', args: { scene: { plan: 'light' } } }
export const PlanPlus: Story = { name: 'PlanPlus', args: { scene: { plan: 'plus' } } }
export const PlanPro: Story = { name: 'PlanPro', args: { scene: { plan: 'pro' } } }
