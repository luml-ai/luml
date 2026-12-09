import type { Meta, StoryObj } from '@storybook/vue3-vite'
import { expect, userEvent, within } from 'storybook/test'
import SkillsScene from './SkillsScene.vue'
import { featureReviewArchive, notASkillArchive } from './fixtures'
import { fieldControl, lastDialog, openListbox, openSkillSettings, page, pickOption } from './play'

const meta = {
  title: 'OrganizationPage/Skills',
  component: SkillsScene,
  args: { scene: { page: 'skills' } },
  play: async ({ canvasElement }) => {
    await within(canvasElement).findByRole('link', { name: 'feature-review' })
  },
} satisfies Meta<typeof SkillsScene>
export default meta
type Story = StoryObj<typeof meta>

async function openAddSkill(canvas: HTMLElement): Promise<HTMLElement> {
  await userEvent.click(await within(canvas).findByRole('button', { name: 'Add skill' }))
  await page(canvas).findByText('Accepts .luml skill artifacts')
  return lastDialog(canvas)
}

// The file input is hidden behind its label, so the pointer check is off.
async function chooseFile(dialog: HTMLElement, file: File): Promise<void> {
  const input = dialog.querySelector<HTMLInputElement>('input[type="file"]')!
  await userEvent.setup({ pointerEventsCheck: 0 }).upload(input, file)
}

async function openAgents(canvas: HTMLElement): Promise<HTMLElement> {
  const dialog = await openSkillSettings(canvas)
  await openListbox(canvas, fieldControl(dialog, 'skill-settings-agents', '.p-multiselect'))
  return dialog
}

export const Skills: Story = { name: 'Skills' }
export const ManyAgents: Story = {
  name: 'ManyAgents',
  args: { scene: { page: 'skills', many: true } },
  play: async ({ canvasElement }) => {
    await within(canvasElement).findByRole('link', { name: 'Iris' })
  },
}
export const SkillsBucket: Story = {
  name: 'SkillsBucket',
  args: { scene: { page: 'skills', bucket: 'missing' } },
  play: async ({ canvasElement }) => {
    await within(canvasElement).findByText('Choose a bucket for skills')
  },
}
export const SkillsBucketPicked: Story = {
  name: 'SkillsBucketPicked',
  args: { scene: { page: 'skills', bucket: 'missing' } },
  play: async ({ canvasElement }) => {
    const select = await within(canvasElement).findByRole('combobox', { name: 'Bucket for skills' })
    await openListbox(canvasElement, select)
    await pickOption(canvasElement, 'luml-artifacts-eu')
    await expect(within(canvasElement).getByRole('button', { name: 'Use bucket' })).toBeEnabled()
  },
}
export const SkillsNoBucket: Story = {
  name: 'SkillsNoBucket',
  args: { scene: { page: 'skills', bucket: 'none' } },
  play: async ({ canvasElement }) => {
    await within(canvasElement).findByText('Connect a bucket first')
  },
}
export const AddSkill: Story = {
  name: 'AddSkill',
  play: async ({ canvasElement }) => {
    await openAddSkill(canvasElement)
  },
}
export const AddSkillFile: Story = {
  name: 'AddSkillFile',
  play: async ({ canvasElement }) => {
    const dialog = await openAddSkill(canvasElement)
    await chooseFile(dialog, featureReviewArchive())
    await within(dialog).findByText('feature-review.luml')
    await expect(within(dialog).getByRole('button', { name: 'Add' })).toBeEnabled()
  },
}
export const AddSkillError: Story = {
  name: 'AddSkillError',
  play: async ({ canvasElement }) => {
    const dialog = await openAddSkill(canvasElement)
    await chooseFile(dialog, notASkillArchive())
    await within(dialog).findByText(/Something went wrong/)
    await expect(within(dialog).getByRole('button', { name: 'Add' })).toBeDisabled()
  },
}
export const SkillSettings: Story = {
  name: 'SkillSettings',
  play: async ({ canvasElement }) => {
    await openSkillSettings(canvasElement)
  },
}
export const SkillSettingsFollowOpen: Story = {
  name: 'SkillSettingsFollowOpen',
  play: async ({ canvasElement }) => {
    const dialog = await openSkillSettings(canvasElement)
    await openListbox(
      canvasElement,
      within(dialog).getByRole('combobox', { name: 'Version for Codie' }),
    )
    await page(canvasElement).findByText('Follow a stage')
  },
}
export const SkillSettingsAgentsOpen: Story = {
  name: 'SkillSettingsAgentsOpen',
  play: async ({ canvasElement }) => {
    await openAgents(canvasElement)
  },
}
export const SkillSettingsRemoveAgent: Story = {
  name: 'SkillSettingsRemoveAgent',
  play: async ({ canvasElement }) => {
    const dialog = await openAgents(canvasElement)
    await pickOption(canvasElement, /Orbie/)
    await userEvent.keyboard('{Escape}')
    await within(dialog).findByText('Orbie has feature-review.')
  },
}
export const SkillSettingsRetired: Story = {
  name: 'SkillSettingsRetired',
  args: { scene: { page: 'skills', retiredLumen: true } },
  play: async ({ canvasElement }) => {
    await openAgents(canvasElement)
    await page(canvasElement).findByRole('option', { name: /Codie/ })
    await expect(page(canvasElement).queryByRole('option', { name: /Lumen/ })).toBeNull()
  },
}
export const DeleteSkill: Story = {
  name: 'DeleteSkill',
  play: async ({ canvasElement }) => {
    const dialog = await openSkillSettings(canvasElement)
    await userEvent.click(within(dialog).getByRole('button', { name: 'Delete skill' }))
    await page(canvasElement).findByText('Delete feature-review?')
  },
}
