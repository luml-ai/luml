import type { Meta, StoryObj } from '@storybook/vue3-vite'
import OrganizationLimits from '@/components/organizations/OrganizationLimits.vue'
import type { OrganizationLimitUsage } from '@/lib/api/api.interfaces'

const meta = {
  title: 'Organizations/OrganizationLimits',
  component: OrganizationLimits,
  parameters: { layout: 'fullscreen' },
  decorators: [
    (story) => ({
      components: { story },
      template: '<div style="width: fit-content; padding: 16px"><story /></div>',
    }),
  ],
} satisfies Meta<typeof OrganizationLimits>
export default meta
type Story = StoryObj<typeof meta>

function rows(
  members: [number, number],
  orbits: [number, number],
  satellites: [number, number],
  artifacts: [number, number],
  agents: [number, number],
): OrganizationLimitUsage[] {
  return Object.entries({ members, orbits, satellites, artifacts, agents }).map(
    ([name, [used, limit]]) => ({
      name,
      label: `${name === 'members' ? 'users' : name} limit per organization`,
      used,
      limit,
    }),
  )
}

export const Scale: Story = { args: { rows: rows([4, 10], [3, 5], [3, 10], [42, 1000], [3, 10]) } }
export const Light: Story = { args: { rows: rows([1, 1], [1, 1], [1, 1], [12, 50], [1, 1]) } }
export const Plus: Story = { args: { rows: rows([3, 3], [1, 1], [1, 2], [120, 300], [1, 1]) } }
export const Pro: Story = { args: { rows: rows([4, 5], [1, 1], [3, 5], [410, 1000], [1, 1]) } }
