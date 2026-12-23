import { userEvent, within } from 'storybook/test'
import { lastDialog, page } from '../skills/play'

/** The Secret settings of GITHUB_TOKEN, from the gear in its row. */
export async function openSecretSettings(canvas: HTMLElement): Promise<HTMLElement> {
  await userEvent.click(
    await within(canvas).findByRole('button', { name: 'Settings of GITHUB_TOKEN' }),
  )
  await page(canvas).findByText('The saved key is not shown again. Type a new one to replace it.')
  return lastDialog(canvas)
}

export async function openProfileSecrets(canvas: HTMLElement): Promise<void> {
  await userEvent.click(await within(canvas).findByRole('tab', { name: 'Secrets' }))
  await within(canvas).findByRole('heading', { name: /^Own secrets/ })
}
