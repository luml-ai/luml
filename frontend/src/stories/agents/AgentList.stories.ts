import type { Meta, StoryObj } from '@storybook/vue3-vite'
import AgentList from '@/components/agents/AgentList.vue'
import { manyAgents, profileLink, withAgentStoryPadding } from './fixtures'

const meta = {
  title: 'AgentName/AgentList',
  component: AgentList,
  parameters: { layout: 'fullscreen' },
  decorators: [withAgentStoryPadding],
  args: { agents: manyAgents.slice(0, 2), linkTo: profileLink },
} satisfies Meta<typeof AgentList>

export default meta
type Story = StoryObj<typeof meta>

export const Row: Story = {}
export const RowMany: Story = { name: 'RowMany', args: { agents: manyAgents } }
export const Empty: Story = { args: { agents: [] } }
export const Column: Story = { args: { agents: manyAgents.slice(0, 4), layout: 'column' } }
export const InField: Story = {
  name: 'InField',
  args: { agents: manyAgents, linkTo: undefined },
}
