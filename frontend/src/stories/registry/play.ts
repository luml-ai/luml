import { expect, userEvent, waitFor, within } from 'storybook/test'

async function openOverlay(canvas: HTMLElement, field: Element): Promise<void> {
  await userEvent.click(field)
  await waitFor(() => expect(canvas.ownerDocument.querySelector('[role="listbox"]')).not.toBeNull())
}

export async function openFilter(canvas: HTMLElement, placeholder: string): Promise<void> {
  const label = await within(canvas).findByText(placeholder, { selector: '.p-placeholder' })
  await openOverlay(canvas, label.closest('.p-multiselect')!)
}

export async function openFieldSelect(dialog: HTMLElement, fieldId: string): Promise<void> {
  const field = dialog.querySelector(`label[for="${fieldId}"]`)?.parentElement
  const select = field?.querySelector('.p-select')
  if (!select) throw new Error(`Missing select for ${fieldId}`)
  await openOverlay(dialog, select)
}

export async function openDialog(canvas: HTMLElement, button: string): Promise<HTMLElement> {
  await userEvent.click(await within(canvas).findByRole('button', { name: button }))
  const dialogs = await within(canvas.ownerDocument.body).findAllByRole('dialog')
  return dialogs.at(-1)!
}
