import type { Meta, StoryObj } from '@storybook/vue3-vite'
import { expect, fireEvent, userEvent, waitFor, within } from 'storybook/test'
import OrganizationScene from '../organization/OrganizationScene.vue'
import { importedRole, role } from './fixtures'

async function openRole(canvas: HTMLElement): Promise<HTMLElement> {
  const view = within(canvas)
  await userEvent.click(await view.findByRole('tab', { name: 'Role' }))
  return view.findByRole('textbox', { name: 'Role' })
}

async function upload(canvas: HTMLElement, file: File): Promise<void> {
  const picker = canvas.querySelector<HTMLInputElement>('input[type=file]')
  if (!picker) throw new Error('Missing Role file picker')
  await userEvent.upload(picker, file, { applyAccept: false })
}

const meta = {
  title: 'AgentProfilePage/Role',
  component: OrganizationScene,
  args: { scene: { profile: 'online' } },
  play: async ({ canvasElement }) => {
    await openRole(canvasElement)
  },
} satisfies Meta<typeof OrganizationScene>
export default meta
type Story = StoryObj<typeof meta>

export const Role: Story = { name: 'Role' }
export const RoleEmpty: Story = {
  name: 'RoleEmpty',
  args: { scene: { profile: 'online', role: '' } },
}
export const RoleChanged: Story = {
  name: 'RoleChanged',
  args: { scene: { profile: 'online', role: role.trimEnd() } },
  play: async ({ canvasElement }) => {
    await fireEvent.input(await openRole(canvasElement), { target: { value: role } })
  },
}
export const RoleSaved: Story = {
  ...RoleChanged,
  name: 'RoleSaved',
  play: async ({ canvasElement }) => {
    await fireEvent.input(await openRole(canvasElement), { target: { value: role } })
    await userEvent.click(within(canvasElement).getByRole('button', { name: 'Save changes' }))
    await within(canvasElement.ownerDocument.body).findByText("Orbie's Role is saved.")
  },
}
export const RoleImportReplace: Story = {
  ...RoleChanged,
  name: 'RoleImportReplace',
  play: async ({ canvasElement }) => {
    await fireEvent.input(await openRole(canvasElement), { target: { value: role } })
    await upload(canvasElement, new File([importedRole], 'role.md'))
    await within(canvasElement.ownerDocument.body).findByRole('dialog', {
      name: 'Import over your changes?',
    })
  },
}
export const RoleImporting: Story = {
  ...RoleEmpty,
  name: 'RoleImporting',
  play: async ({ canvasElement }) => {
    await openRole(canvasElement)
    const file = new File([importedRole], 'role.md')
    file.arrayBuffer = () => new Promise<ArrayBuffer>(() => {})
    await upload(canvasElement, file)
    await within(canvasElement).findByRole('button', { name: 'Importing' })
  },
}
export const RoleImported: Story = {
  ...RoleEmpty,
  name: 'RoleImported',
  play: async ({ canvasElement }) => {
    const field = await openRole(canvasElement)
    await upload(canvasElement, new File([importedRole], 'role.md'))
    await waitFor(() => expect(field).toHaveValue(importedRole))
  },
}
export const RoleImportError: Story = {
  ...RoleEmpty,
  name: 'RoleImportError',
  play: async ({ canvasElement }) => {
    await openRole(canvasElement)
    await upload(canvasElement, new File([], 'agent-notes.pdf'))
    await within(canvasElement.ownerDocument.body).findByText('Import failed')
  },
}
export const NotPairedRole: Story = {
  name: 'NotPairedRole',
  args: { scene: { profile: 'not_paired' } },
}
export const RetiredRole: Story = {
  name: 'RetiredRole',
  args: { scene: { profile: 'retired' } },
}
