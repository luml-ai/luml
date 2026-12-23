import type { Meta, StoryObj } from '@storybook/vue3-vite'
import { userEvent, within } from 'storybook/test'
import SecretsScene from './SecretsScene.vue'
import { lastDialog, openListbox, page, pickOption } from '../skills/play'
import { openProfileSecrets } from './play'

const meta = {
  title: 'AgentProfilePage/Secrets',
  component: SecretsScene,
  args: { scene: { page: 'profile' } },
  play: async ({ canvasElement }) => {
    await openProfileSecrets(canvasElement)
  },
} satisfies Meta<typeof SecretsScene>
export default meta
type Story = StoryObj<typeof meta>

export const Secrets: Story = { name: 'Secrets' }
export const AssignSecret: Story = {
  name: 'AssignSecret',
  play: async ({ canvasElement }) => {
    await openProfileSecrets(canvasElement)
    await userEvent.click(within(canvasElement).getByRole('button', { name: /Add secret/ }))
    await page(canvasElement).findByText('Secrets of the organization')
    const dialog = await lastDialog(canvasElement)
    await openListbox(
      canvasElement,
      (await within(dialog).findByText('Select secrets')).closest('.p-multiselect')!,
    )
    await pickOption(canvasElement, 'SLACK_WEBHOOK')
    await userEvent.keyboard('{Escape}')
  },
}
export const CreateSecret: Story = {
  name: 'CreateSecret',
  play: async ({ canvasElement }) => {
    await openProfileSecrets(canvasElement)
    await userEvent.click(within(canvasElement).getByRole('button', { name: /Create secret/ }))
    await page(canvasElement).findByText('Create a new secret')
  },
}
export const OwnSettings: Story = {
  name: 'OwnSettings',
  play: async ({ canvasElement }) => {
    await openProfileSecrets(canvasElement)
    await userEvent.click(
      within(canvasElement).getByRole('button', { name: 'Settings of WANDB_API_KEY' }),
    )
    await page(canvasElement).findByText('Secret settings')
  },
}
export const DeleteOwn: Story = {
  name: 'DeleteOwn',
  play: async ({ canvasElement }) => {
    await openProfileSecrets(canvasElement)
    await userEvent.click(
      within(canvasElement).getByRole('button', { name: 'Delete WANDB_API_KEY' }),
    )
    await page(canvasElement).findByText('It is deleted from Orbie and cannot be undone.')
  },
}
export const RetiredSecrets: Story = {
  name: 'RetiredSecrets',
  args: { scene: { page: 'profile', retiredProfile: true } },
}
export const SecretsNotDeclared: Story = {
  name: 'SecretsNotDeclared',
  args: { scene: { page: 'profile', undeclared: true } },
  play: async ({ canvasElement }) => {
    await userEvent.click(await within(canvasElement).findByRole('tab', { name: 'Secrets' }))
    await within(canvasElement).findByText('The client of Orbie does not support secrets.')
  },
}
