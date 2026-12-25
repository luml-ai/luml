import type { Meta, StoryObj } from '@storybook/vue3-vite'
import { expect, userEvent, waitFor, within } from 'storybook/test'
import OrganizationScene from './OrganizationScene.vue'

const meta = {
  title: 'OrganizationPage/PairAgent',
  component: OrganizationScene,
  args: { scene: { pairing: 'empty' } },
} satisfies Meta<typeof OrganizationScene>
export default meta
type Story = StoryObj<typeof meta>

async function openForm(canvasElement: HTMLElement) {
  const add = await within(canvasElement).findByRole('button', { name: 'Add agent' })
  await waitFor(() => expect(add).toBeEnabled())
  await userEvent.click(add)
  return within(canvasElement.ownerDocument.body)
}

async function fillForm(canvasElement: HTMLElement) {
  const body = await openForm(canvasElement)
  await userEvent.type(await body.findByPlaceholderText('Name your agent'), 'Shiny 01')
  await userEvent.click(body.getByRole('combobox', { name: /Bucket for memory/ }))
  await userEvent.click(await body.findByRole('option', { name: 'luml-artifacts-eu' }))
  return body
}

async function createAgent(canvasElement: HTMLElement) {
  const body = await fillForm(canvasElement)
  await userEvent.click(body.getByRole('button', { name: 'Create' }))
  await body.findByRole('dialog', { name: 'Pair agent' })
  return body
}

export const AddAgent: Story = {
  name: 'AddAgent',
  play: async ({ canvasElement }) => {
    await openForm(canvasElement)
  },
}
export const AddAgentFilled: Story = {
  name: 'AddAgentFilled',
  play: async ({ canvasElement }) => {
    await fillForm(canvasElement)
  },
}
export const PairKey: Story = {
  name: 'PairKey',
  play: async ({ canvasElement }) => {
    await createAgent(canvasElement)
  },
}
export const PairCopied: Story = {
  name: 'PairCopied',
  play: async ({ canvasElement }) => {
    const body = await createAgent(canvasElement)
    const clipboardUser = userEvent.setup()
    await clipboardUser.click(body.getByRole('button', { name: 'Copy pairing key' }))
    await body.findByRole('button', { name: 'Pairing key copied' })
  },
}
export const NotPaired: Story = { name: 'NotPaired', args: { scene: { pairing: 'created' } } }
export const ContinuePairing: Story = {
  ...NotPaired,
  name: 'ContinuePairing',
  play: async ({ canvasElement }) => {
    await userEvent.click(
      await within(canvasElement).findByRole('button', { name: 'Continue pairing' }),
    )
  },
}
