import type { Meta, StoryObj } from '@storybook/vue3-vite'
import { userEvent, within } from 'storybook/test'
import OrganizationScene from '../organization/OrganizationScene.vue'

const meta = {
  title: 'AgentProfilePage/ManageAgent',
  component: OrganizationScene,
  args: { scene: { profile: 'online' } },
} satisfies Meta<typeof OrganizationScene>
export default meta
type Story = StoryObj<typeof meta>

async function openDialog(
  canvas: HTMLElement,
  button: string,
  title: string,
): Promise<HTMLElement> {
  await userEvent.click(await within(canvas).findByRole('button', { name: button }))
  return within(canvas.ownerDocument.body).findByRole('dialog', { name: title })
}

export const EditAgent: Story = {
  name: 'EditAgent',
  play: async ({ canvasElement }) => {
    await openDialog(canvasElement, 'Edit agent', 'Edit agent')
  },
}
export const RePairConfirm: Story = {
  name: 'RePairConfirm',
  args: { scene: { profile: 'offline' } },
  play: async ({ canvasElement }) => {
    await openDialog(canvasElement, 'Re-pair', 'Re-pair Orbie?')
  },
}
export const RePair: Story = {
  ...RePairConfirm,
  name: 'RePair',
  play: async ({ canvasElement }) => {
    const dialog = await openDialog(canvasElement, 'Re-pair', 'Re-pair Orbie?')
    await userEvent.click(within(dialog).getByRole('button', { name: 'Re-pair' }))
    await within(canvasElement.ownerDocument.body).findByRole('dialog', { name: 'Re-pair Orbie' })
  },
}
export const Retire: Story = {
  name: 'Retire',
  play: async ({ canvasElement }) => {
    await openDialog(canvasElement, 'Retire agent', 'Retire Orbie?')
  },
}
export const DeleteAgent: Story = {
  name: 'DeleteAgent',
  play: async ({ canvasElement }) => {
    await openDialog(canvasElement, 'Delete agent', 'Delete Orbie?')
  },
}
export const DeleteNotPaired: Story = {
  name: 'DeleteNotPaired',
  args: { scene: { profile: 'not_paired' } },
  play: async ({ canvasElement }) => {
    await openDialog(canvasElement, 'Delete agent', 'Delete Shiny 01?')
  },
}
export const DeleteRetired: Story = {
  ...DeleteAgent,
  name: 'DeleteRetired',
  args: { scene: { profile: 'retired' } },
}
