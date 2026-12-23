import type { Meta, StoryObj } from '@storybook/vue3-vite'
import { userEvent, within } from 'storybook/test'
import OrganizationScene from '../organization/OrganizationScene.vue'

async function openOrbits(canvas: HTMLElement): Promise<void> {
  const view = within(canvas)
  await userEvent.click(await view.findByRole('tab', { name: 'Orbits' }))
  await view.findByRole('table', { name: 'Agent orbits' })
}

const meta = {
  title: 'AgentProfilePage/Orbits',
  component: OrganizationScene,
  args: { scene: { profile: 'online' } },
  play: async ({ canvasElement }) => openOrbits(canvasElement),
} satisfies Meta<typeof OrganizationScene>
export default meta
type Story = StoryObj<typeof meta>

export const Orbits: Story = { name: 'Orbits' }
export const AddToOrbit: Story = {
  name: 'AddToOrbit',
  play: async ({ canvasElement }) => {
    await openOrbits(canvasElement)
    await userEvent.click(within(canvasElement).getByRole('button', { name: 'Add to orbit' }))
    const body = within(canvasElement.ownerDocument.body)
    const dialog = within(await body.findByRole('dialog', { name: 'Add to orbit' }))
    await userEvent.click(dialog.getByText('Select orbits'))
    await userEvent.click(await body.findByRole('option', { name: 'Fraud detection' }))
    await userEvent.click(dialog.getByText('Fraud detection', { exact: true }))
  },
}
export const RemoveFromOrbit: Story = {
  name: 'RemoveFromOrbit',
  play: async ({ canvasElement }) => {
    await openOrbits(canvasElement)
    const row = within(canvasElement).getByRole('row', { name: /Churn prediction/ })
    await userEvent.click(within(row).getByRole('button', { name: 'Remove from orbit' }))
    await within(canvasElement.ownerDocument.body).findByRole('dialog', {
      name: 'Remove Orbie from Churn prediction?',
    })
  },
}
export const RetiredOrbits: Story = {
  name: 'RetiredOrbits',
  args: { scene: { profile: 'retired' } },
}
