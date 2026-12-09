import type { Meta, StoryObj } from '@storybook/vue3-vite'
import { userEvent, within } from 'storybook/test'
import SkillsScene from './SkillsScene.vue'
import { lastDialog, openListbox, page, pickOption } from './play'

const meta = {
  title: 'AgentProfilePage/Skills',
  component: SkillsScene,
  args: { scene: { page: 'profile' } },
  play: async ({ canvasElement }) => {
    await openSkillsTab(canvasElement)
  },
} satisfies Meta<typeof SkillsScene>
export default meta
type Story = StoryObj<typeof meta>

async function openSkillsTab(canvas: HTMLElement): Promise<void> {
  await userEvent.click(await within(canvas).findByRole('tab', { name: 'Skills' }))
  await within(canvas).findByRole('heading', { name: 'Organization skills (2)' })
}

async function openAddSkills(canvas: HTMLElement): Promise<HTMLElement> {
  await openSkillsTab(canvas)
  await userEvent.click(within(canvas).getAllByRole('button', { name: 'Add skill' })[0]!)
  await page(canvas).findByText('Skills of the organization')
  return lastDialog(canvas)
}

export const Skills: Story = {
  name: 'Skills',
  play: async ({ canvasElement }) => {
    await openSkillsTab(canvasElement)
    await within(canvasElement).findByRole('heading', { name: 'Own skills (1)' })
  },
}
export const AddOwnSkill: Story = {
  name: 'AddOwnSkill',
  play: async ({ canvasElement }) => {
    await openSkillsTab(canvasElement)
    await within(canvasElement).findByRole('heading', { name: 'Own skills (1)' })
    await userEvent.click(within(canvasElement).getAllByRole('button', { name: 'Add skill' })[1]!)
    await page(canvasElement).findByText('Accepts .luml skill artifacts')
  },
}
export const AssignSkill: Story = {
  name: 'AssignSkill',
  play: async ({ canvasElement }) => {
    const dialog = await openAddSkills(canvasElement)
    await openListbox(
      canvasElement,
      (await within(dialog).findByText('Select skills')).closest('.p-multiselect')!,
    )
    await pickOption(canvasElement, 'sql-style')
    await userEvent.keyboard('{Escape}')
    await within(dialog).findByText('now v2')
  },
}
export const AssignSkillEmpty: Story = {
  name: 'AssignSkillEmpty',
  args: { scene: { page: 'profile', allGiven: true } },
  play: async ({ canvasElement }) => {
    await userEvent.click(await within(canvasElement).findByRole('tab', { name: 'Skills' }))
    await within(canvasElement).findByRole('heading', { name: 'Organization skills (3)' })
    await userEvent.click(within(canvasElement).getAllByRole('button', { name: 'Add skill' })[0]!)
    await page(canvasElement).findByText('No skills to add.')
  },
}
export const SkillSettings: Story = {
  name: 'SkillSettings',
  play: async ({ canvasElement }) => {
    await openSkillsTab(canvasElement)
    await userEvent.click(
      within(canvasElement).getAllByRole('button', { name: 'Skill version' })[0]!,
    )
    await page(canvasElement).findByRole('combobox')
  },
}
export const RetiredSkills: Story = {
  name: 'RetiredSkills',
  args: { scene: { page: 'profile', retiredProfile: true } },
}
