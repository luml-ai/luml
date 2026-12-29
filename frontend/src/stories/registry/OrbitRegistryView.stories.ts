import type { Meta, StoryObj } from '@storybook/vue3-vite'
import { within } from 'storybook/test'
import RegistryScene from './RegistryScene.vue'
import { openDialog, openFieldSelect, openFilter } from './play'

const meta = {
  title: 'RegistrySkills/OrbitRegistryView',
  component: RegistryScene,
  args: { page: 'collections' },
} satisfies Meta<typeof RegistryScene>
export default meta
type Story = StoryObj<typeof meta>

export const CollectionsList: Story = {
  name: 'CollectionsList',
  play: async ({ canvasElement }) => {
    await within(canvasElement).findByText('team-skills')
    await openFilter(canvasElement, 'Type')
  },
}
export const CollectionCreate: Story = {
  name: 'CollectionCreate',
  play: async ({ canvasElement }) => {
    const dialog = await openDialog(canvasElement, 'Create collection')
    await openFieldSelect(dialog, 'type')
  },
}
export const TracksList: Story = {
  name: 'TracksList',
  args: { page: 'tracks' },
  play: async ({ canvasElement }) => {
    await within(canvasElement).findByText('feature-review')
    await openFilter(canvasElement, 'Filter by type')
  },
}
export const TrackCreate: Story = {
  name: 'TrackCreate',
  args: { page: 'tracks' },
  play: async ({ canvasElement }) => {
    const dialog = await openDialog(canvasElement, 'Create track')
    await openFieldSelect(dialog, 'type')
  },
}
