import type { Meta, StoryObj } from '@storybook/vue3-vite'
import { userEvent, within } from 'storybook/test'
import RegistryScene from './RegistryScene.vue'
import SkillsScene from '../skills/SkillsScene.vue'
import type { SkillsScene as Scene } from '../skills/fixtures'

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

const organizationScene = (scene: Scene) => () => ({
  components: { SkillsScene },
  setup: () => ({ scene }),
  template: '<SkillsScene :scene="scene" />',
})

export const Overview: Story = {
  name: 'Overview',
  render: organizationScene({ page: 'version' }),
  play: async ({ canvasElement }) => {
    await within(canvasElement).findByText('Artifact details')
    await within(canvasElement).findByText('c2a81f6d-3e57-4b90-a4d2-71e6f0b3c958')
  },
}
export const Files: Story = {
  name: 'Files',
  render: organizationScene({ page: 'version-files' }),
  play: async ({ canvasElement }) => {
    await within(canvasElement).findByText('Feature review')
  },
}
export const FilesScript: Story = {
  name: 'FilesScript',
  render: organizationScene({ page: 'version-files' }),
  play: async ({ canvasElement }) => {
    const view = within(canvasElement)
    await view.findByText('Feature review')
    await userEvent.click(view.getByText('scripts'))
    await userEvent.click(await view.findByText('check_leakage.py'))
    await view.findByText('scripts/check_leakage.py')
  },
}

// Not drawn: a version of an own skill, with the agent in the breadcrumb in place of Skills.
export const OwnFiles: Story = {
  name: 'OwnFiles',
  render: organizationScene({ page: 'own-version' }),
  play: async ({ canvasElement }) => {
    await within(canvasElement).findByRole('link', { name: 'Orbie' })
    await within(canvasElement).findByText('Feature review')
  },
}
