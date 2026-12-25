import { expect, userEvent, waitFor, within } from 'storybook/test'

export function page(canvas: HTMLElement): ReturnType<typeof within> {
  return within(canvas.ownerDocument.body)
}

export async function lastDialog(canvas: HTMLElement): Promise<HTMLElement> {
  const dialogs = await page(canvas).findAllByRole('dialog')
  return dialogs.at(-1)!
}

export async function openListbox(canvas: HTMLElement, field: Element): Promise<void> {
  await userEvent.click(field)
  await waitFor(() => expect(canvas.ownerDocument.querySelector('[role="listbox"]')).not.toBeNull())
}

export async function pickOption(canvas: HTMLElement, name: string | RegExp): Promise<void> {
  await userEvent.click(await page(canvas).findByRole('option', { name }))
}

export function fieldControl(dialog: HTMLElement, fieldId: string, selector: string): Element {
  const control = dialog
    .querySelector(`label[for="${fieldId}"]`)
    ?.parentElement?.querySelector(selector)
  if (!control) throw new Error(`Missing ${selector} for ${fieldId}`)
  return control
}

/** The Skill settings of feature-review, from the gear on its card. */
export async function openSkillSettings(canvas: HTMLElement): Promise<HTMLElement> {
  const name = await within(canvas).findByRole('link', { name: 'feature-review' })
  const card = name.closest('.card') as HTMLElement
  await userEvent.click(within(card).getByRole('button', { name: 'Skill settings' }))
  await page(canvas).findByText('From SKILL.md of v4, the latest version.')
  return lastDialog(canvas)
}

export async function selectVersions(canvas: HTMLElement, descriptions: string[]): Promise<void> {
  for (const description of descriptions) {
    const row = (await within(canvas).findByText(description)).closest('tr') as HTMLElement
    await userEvent.click(within(row).getByRole('checkbox'))
  }
}
