import type { Meta, StoryObj } from '@storybook/vue3-vite'
import AgentName from '@/components/agents/AgentName.vue'
import { lumen, notPairedAgent, orbie, profileLink, withAgentStoryPadding } from './fixtures'

const meta = {
  title: 'AgentName/AgentName',
  component: AgentName,
  parameters: { layout: 'fullscreen' },
  decorators: [withAgentStoryPadding],
  args: { agent: orbie },
} satisfies Meta<typeof AgentName>

export default meta
type Story = StoryObj<typeof meta>

export const Plain: Story = {}
export const Link: Story = { args: { to: profileLink(orbie) } }
export const WithHarness: Story = {
  name: 'WithHarness',
  args: { to: profileLink(orbie), harness: true },
}
export const Offline: Story = { args: { agent: lumen, to: profileLink(lumen) } }
export const NotPairedHarness: Story = {
  name: 'NotPairedHarness',
  args: { agent: notPairedAgent, to: profileLink(notPairedAgent), harness: true },
}
