import type { Meta, StoryObj } from '@storybook/vue3-vite'
import { expect, userEvent, waitFor, within } from 'storybook/test'
import OrganizationScene from './OrganizationScene.vue'

async function fillForm(canvasElement: HTMLElement, level: 'Organization' | 'Orbit' | 'Personal') {
  const add = await within(canvasElement).findByRole('button', { name: 'Add agent' })
  await waitFor(() => expect(add).toBeEnabled())
  await userEvent.click(add)
  const body = within(canvasElement.ownerDocument.body)
  const dialog = within(await body.findByRole('dialog', { name: 'Add agent' }))
  await userEvent.type(dialog.getByPlaceholderText('Name your agent'), 'Shiny 01')
  await userEvent.click(dialog.getByRole('button', { name: level }))
  if (level === 'Orbit') {
    await userEvent.click(dialog.getByRole('combobox', { name: /Orbit/ }))
    await userEvent.click(await body.findByRole('option', { name: 'Churn prediction' }))
  } else if (level === 'Personal') {
    await userEvent.click(dialog.getByRole('combobox', { name: /User/ }))
    await userEvent.click(await body.findByRole('option', { name: 'Priya Nair' }))
  }
  await userEvent.click(dialog.getByRole('combobox', { name: /Bucket for memory/ }))
  await userEvent.click(await body.findByRole('option', { name: 'luml-artifacts-eu' }))
}

const meta = {
  title: 'OrganizationPage/Levels',
  component: OrganizationScene,
  args: { scene: {} },
} satisfies Meta<typeof OrganizationScene>
export default meta
type Story = StoryObj<typeof meta>

export const Members: Story = { name: 'Members' }
export const AddOrganization: Story = {
  name: 'AddOrganization',
  play: async ({ canvasElement }) => fillForm(canvasElement, 'Organization'),
}
export const AddOrbit: Story = {
  name: 'AddOrbit',
  play: async ({ canvasElement }) => fillForm(canvasElement, 'Orbit'),
}
export const AddPersonal: Story = {
  name: 'AddPersonal',
  play: async ({ canvasElement }) => fillForm(canvasElement, 'Personal'),
}
