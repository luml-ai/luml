import type { Meta, StoryObj } from '@storybook/vue3-vite'
import { userEvent, within } from 'storybook/test'
import RegistryScene from '../registry/RegistryScene.vue'
import SkillsScene from './SkillsScene.vue'
import { lastDialog, openListbox, page, pickOption, selectVersions } from './play'

const meta = {
  title: 'SkillPage/SkillPage',
  component: SkillsScene,
  args: { scene: { page: 'skill' } },
  play: async ({ canvasElement }) => {
    await within(canvasElement).findByText('Checks target leakage across joins.')
  },
} satisfies Meta<typeof SkillsScene>
export default meta
type Story = StoryObj<typeof meta>

const V4 = 'Checks target leakage across joins.'
const V3 = 'Adds a drift check per feature.'
const V2 = 'Reports missing values per column.'
const V1 = 'First version.'

async function selectAndClick(canvas: HTMLElement, rows: string[], button: string) {
  await selectVersions(canvas, rows)
  await userEvent.click(within(canvas).getByRole('button', { name: button }))
}

export const Versions: Story = { name: 'Versions' }
export const VersionSelected: Story = {
  name: 'VersionSelected',
  play: async ({ canvasElement }) => {
    await selectVersions(canvasElement, [V4])
    await within(canvasElement).findByText('1 Selected')
  },
}
export const AddVersion: Story = {
  name: 'AddVersion',
  play: async ({ canvasElement }) => {
    await userEvent.click(await within(canvasElement).findByRole('button', { name: 'Add version' }))
    await page(canvasElement).findByText('Accepts .luml skill artifacts')
  },
}
export const StagingOnly: Story = {
  name: 'StagingOnly',
  play: async ({ canvasElement }) => {
    await selectAndClick(canvasElement, [V2], 'Settings')
    const dialog = await lastDialog(canvasElement)
    await openListbox(canvasElement, within(dialog).getByRole('combobox', { name: 'Stage' }))
    await pickOption(canvasElement, 'Staging')
    await within(dialog).findByText('Staging is on v4.')
  },
}
export const SettingsInUse: Story = {
  name: 'SettingsInUse',
  play: async ({ canvasElement }) => {
    await selectAndClick(canvasElement, [V3], 'Settings')
    await page(canvasElement).findByText(/Orbie uses v3\./)
  },
}
export const RemoveInUse: Story = {
  name: 'RemoveInUse',
  play: async ({ canvasElement }) => {
    await selectAndClick(canvasElement, [V3], 'Delete')
    await page(canvasElement).findByText('v3 is in use')
  },
}
export const RemoveVersion: Story = {
  name: 'RemoveVersion',
  play: async ({ canvasElement }) => {
    await selectAndClick(canvasElement, [V2], 'Delete')
    await page(canvasElement).findByText('Delete v2?')
  },
}
export const RemoveVersions: Story = {
  name: 'RemoveVersions',
  play: async ({ canvasElement }) => {
    await selectAndClick(canvasElement, [V2, V1], 'Delete')
    await page(canvasElement).findByText('Delete v2 and v1?')
  },
}
export const InRegistry: Story = {
  name: 'InRegistry',
  render: () => ({ components: { RegistryScene }, template: '<RegistryScene page="track" />' }),
  play: async ({ canvasElement }) => {
    await within(canvasElement).findByText('feature-review-joins')
  },
}

// Not drawn: the page of an own skill, with the agent in the breadcrumb in place of Skills.
export const OwnSkill: Story = {
  name: 'OwnSkill',
  args: { scene: { page: 'own-skill' } },
  play: async ({ canvasElement }) => {
    await within(canvasElement).findByText('Adds tenure.')
    await within(canvasElement).findAllByRole('link', { name: 'Orbie' })
  },
}
