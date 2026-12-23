import type { Meta, StoryObj } from '@storybook/vue3-vite'
import AgentStatus from '@/components/agents/AgentStatus.vue'
import { withAgentStoryPadding } from './fixtures'

const meta = {
  title: 'AgentStatus/AgentStatus',
  component: AgentStatus,
  parameters: { layout: 'fullscreen' },
  decorators: [withAgentStoryPadding],
  args: { status: 'online' },
} satisfies Meta<typeof AgentStatus>

export default meta
type Story = StoryObj<typeof meta>

export const Online: Story = {}
export const Offline: Story = { args: { status: 'offline' } }
export const NotPaired: Story = { name: 'NotPaired', args: { status: 'not_paired' } }
export const Retired: Story = { args: { status: 'retired' } }
export const Compact: Story = { args: { compact: true } }
