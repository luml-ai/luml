import type { Meta, StoryObj } from '@storybook/vue3-vite'
import { expect, userEvent, waitFor, within } from 'storybook/test'
import SecretsScene from './SecretsScene.vue'
import { fieldControl, lastDialog, openListbox, page, pickOption } from '../skills/play'
import { openSecretSettings } from './play'

const meta = {
  title: 'OrganizationPage/Secrets',
  component: SecretsScene,
  args: { scene: { page: 'secrets' } },
  play: async ({ canvasElement }) => {
    await within(canvasElement).findByRole('heading', { name: 'Secrets (3)' })
  },
} satisfies Meta<typeof SecretsScene>
export default meta
type Story = StoryObj<typeof meta>

async function openAgents(canvas: HTMLElement): Promise<HTMLElement> {
  const dialog = await openSecretSettings(canvas)
  await openListbox(canvas, fieldControl(dialog, 'secret-settings-agents', '.p-multiselect'))
  return dialog
}

async function openDelete(canvas: HTMLElement): Promise<void> {
  const dialog = await openSecretSettings(canvas)
  await userEvent.click(within(dialog).getByRole('button', { name: 'Delete secret' }))
  await page(canvas).findByText('Delete GITHUB_TOKEN?')
}

export const Secrets: Story = { name: 'Secrets' }
export const ManyAgents: Story = {
  name: 'ManyAgents',
  args: { scene: { page: 'secrets', many: true } },
  play: async ({ canvasElement }) => {
    await within(canvasElement).findByText(/^\+\d+$/)
  },
}
export const NoSecrets: Story = {
  name: 'NoSecrets',
  args: { scene: { page: 'secrets', empty: true } },
  play: async ({ canvasElement }) => {
    await within(canvasElement).findByText('No secrets yet')
  },
}
export const AddSecret: Story = {
  name: 'AddSecret',
  play: async ({ canvasElement }) => {
    await userEvent.click(
      await within(canvasElement).findByRole('button', { name: /Create secret/ }),
    )
    await page(canvasElement).findByText('Create a new secret')
    const dialog = await lastDialog(canvasElement)
    await userEvent.type(within(dialog).getByLabelText('Name'), 'SLACK_WEBHOOK')
    const tags = within(dialog).getByLabelText('Tags')
    await userEvent.type(tags, 'alerts')
    await waitFor(() => expect(tags).toHaveAttribute('aria-expanded', 'true'))
    // The suggestion in the overlay, not the chips, which are options too.
    const options = await page(canvasElement).findAllByRole('option', { name: 'alerts' })
    await userEvent.click(options.at(-1)!)
    await waitFor(() => expect(dialog.querySelector('[data-pc-section="chipitem"]')).not.toBeNull())
    await userEvent.type(within(dialog).getByLabelText('Secret key'), 'hooks-slack-1')
    await openListbox(canvasElement, fieldControl(dialog, 'secret-create-agents', '.p-multiselect'))
    await pickOption(canvasElement, /Orbie/)
    await userEvent.keyboard('{Escape}')
    await expect(within(dialog).getByRole('button', { name: 'Create' })).toBeEnabled()
  },
}
export const EditSecret: Story = {
  name: 'EditSecret',
  play: async ({ canvasElement }) => {
    await openSecretSettings(canvasElement)
  },
}
export const EditSecretAgents: Story = {
  name: 'EditSecretAgents',
  play: async ({ canvasElement }) => {
    await openAgents(canvasElement)
  },
}
export const EditSecretRemoveAgent: Story = {
  name: 'EditSecretRemoveAgent',
  play: async ({ canvasElement }) => {
    const dialog = await openAgents(canvasElement)
    await pickOption(canvasElement, /Orbie/)
    await userEvent.keyboard('{Escape}')
    await within(dialog).findByText('Orbie has GITHUB_TOKEN.')
  },
}
export const RemoveSecret: Story = {
  name: 'RemoveSecret',
  play: async ({ canvasElement }) => {
    await openDelete(canvasElement)
    await page(canvasElement).findByText(/assigned to: Orbie and Codie\./)
  },
}
export const RemoveSecretRetired: Story = {
  name: 'RemoveSecretRetired',
  args: { scene: { page: 'secrets', retiredLumen: true } },
  play: async ({ canvasElement }) => {
    await openDelete(canvasElement)
    await page(canvasElement).findByText(/assigned to: Orbie and Codie\./)
  },
}
