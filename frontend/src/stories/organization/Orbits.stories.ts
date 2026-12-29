import type { Meta, StoryObj } from '@storybook/vue3-vite'
import { userEvent, within } from 'storybook/test'
import OrganizationScene from './OrganizationScene.vue'

const meta = {
  title: 'OrganizationPage/Orbits',
  component: OrganizationScene,
  args: { scene: { orbits: true } },
} satisfies Meta<typeof OrganizationScene>
export default meta
type Story = StoryObj<typeof meta>

async function manageMembers(canvasElement: HTMLElement) {
  const body = within(canvasElement.ownerDocument.body)
  await userEvent.click(
    await within(canvasElement).findByRole('button', {
      name: 'Manage members of Churn prediction',
    }),
  )
  await userEvent.click(await body.findByRole('combobox', { name: 'Orbit role for Maya Chen' }))
  await userEvent.click(await body.findByRole('option', { name: 'Admin' }))
  return body
}

export const ManageOrbitMembers: Story = {
  name: 'ManageOrbitMembers',
  play: async ({ canvasElement }) => {
    await manageMembers(canvasElement)
  },
}
export const RemoveAgentFromOrbit: Story = {
  name: 'RemoveAgentFromOrbit',
  play: async ({ canvasElement }) => {
    const body = await manageMembers(canvasElement)
    await userEvent.click(await body.findByRole('button', { name: 'Remove Orbie from orbit' }))
    await body.findByText('Orbie can no longer be assigned tasks in Churn prediction.')
  },
}
export const CreateOrbit: Story = {
  name: 'CreateOrbit',
  play: async ({ canvasElement }) => {
    const body = within(canvasElement.ownerDocument.body)
    await userEvent.click(await within(canvasElement).findByRole('button', { name: 'New Orbit' }))
    await userEvent.type(
      await body.findByPlaceholderText('e.g. Data Science Core, Growth Experiments'),
      'Forecast reviews',
    )
    await userEvent.click(body.getByText('Select users and agents to add to this Orbit'))
    await userEvent.click(await body.findByRole('option', { name: 'Maya Chen' }))
    await userEvent.click(await body.findByRole('option', { name: /Orbie/ }))
    await userEvent.keyboard('{Escape}')
    await userEvent.click(body.getByRole('combobox', { name: 'Orbit role for Maya Chen' }))
    await userEvent.click(await body.findByRole('option', { name: 'admin' }))
    await userEvent.click(body.getByRole('combobox', { name: 'Bucket' }))
    await userEvent.click(await body.findByRole('option', { name: 'luml-artifacts-eu' }))
  },
}
