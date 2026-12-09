import type { Meta, StoryObj } from '@storybook/vue3-vite'
import { within } from 'storybook/test'
import RegistryScene from './RegistryScene.vue'

const meta = {
  title: 'SkillArtifactPage/SkillArtifactPage',
  component: RegistryScene,
  args: { page: 'artifact' },
} satisfies Meta<typeof RegistryScene>
export default meta
type Story = StoryObj<typeof meta>

export const RegistryOverview: Story = {
  name: 'RegistryOverview',
  play: async ({ canvasElement }) => {
    await within(canvasElement).findByText('Artifact details')
  },
}
export const RegistryFiles: Story = {
  name: 'RegistryFiles',
  args: { page: 'artifact-files' },
  play: async ({ canvasElement }) => {
    await within(canvasElement).findByText('Feature review')
  },
}
