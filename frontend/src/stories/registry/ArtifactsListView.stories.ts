import type { Meta, StoryObj } from '@storybook/vue3-vite'
import { within } from 'storybook/test'
import RegistryScene from './RegistryScene.vue'
import { openDialog } from './play'

const meta = {
  title: 'RegistrySkills/ArtifactsListView',
  component: RegistryScene,
  args: { page: 'collection' },
} satisfies Meta<typeof RegistryScene>
export default meta
type Story = StoryObj<typeof meta>

export const SkillArtifacts: Story = {
  name: 'SkillArtifacts',
  play: async ({ canvasElement }) => {
    await within(canvasElement).findByText('feature-review-drift')
  },
}
export const AddSkillArtifact: Story = {
  name: 'AddSkillArtifact',
  play: async ({ canvasElement }) => {
    const dialog = await openDialog(canvasElement, 'Add artifact')
    await within(dialog).findByText('Accepts a .luml skill artifact')
  },
}
