import { test, expect } from './fixtures/test'
import { mockCollectionsBaseline, orbitRegistryUrl } from './fixtures/collections'

test.beforeEach(async ({ apiMocks }) => {
  await mockCollectionsBaseline(apiMocks)
})

test('Clear name validates a previously visited account name without moving focus', async ({
  page,
}) => {
  await page.goto(orbitRegistryUrl)
  await page.getByRole('button', { name: /Owner User/ }).click()
  await page.getByRole('button', { name: 'Account', exact: true }).click()
  const dialog = page.getByRole('dialog', { name: /account settings/i })
  const name = dialog.getByLabel('Name', { exact: true })
  await name.focus()
  await name.blur()
  await name.focus()
  await dialog.getByRole('button', { name: 'Clear name' }).click()
  await expect(name).toBeFocused()
  await expect(name).toHaveAccessibleDescription('Name must be more 3 characters')
})

test('removing all stage chips validates on leaving the tag control', async ({
  page,
  apiMocks,
}) => {
  await apiMocks.get('**/tracks?*', { items: [], cursor: null })
  await page.goto(orbitRegistryUrl + '/tracks')
  await page.getByRole('button', { name: 'Create track' }).click()
  const dialog = page.getByRole('dialog')
  for (const stage of ['Production', 'Pre-Production', 'Staging']) {
    await dialog.getByRole('button', { name: 'Remove ' + stage }).click()
  }
  await expect(dialog.getByText('At least one stage is required')).toBeHidden()
  await dialog.getByLabel('Name', { exact: true }).focus()
  await expect(dialog.getByText('At least one stage is required')).toBeVisible()
})

test('local Flow validates address and port independently before checking connectivity', async ({
  page,
  apiMocks,
}) => {
  await apiMocks.get('**/flows*', [])
  await page.goto(orbitRegistryUrl + '/flow')
  await page.getByTestId('add-flow').click()
  await page.getByTestId('choice-local').click()
  const address = page.getByLabel('Address')
  const port = page.getByRole('spinbutton')
  await address.clear()
  await expect(address).not.toHaveAttribute('aria-invalid', 'true')
  await port.clear()
  await expect(address).toHaveAttribute('aria-invalid', 'true')
  await expect(port).not.toHaveAttribute('aria-invalid', 'true')
  await port.blur()
  await expect(port).toHaveAttribute('aria-invalid', 'true')
  await page.getByRole('button', { name: 'Add', exact: true }).click()
  await address.fill('localhost')
  await expect(address).not.toHaveAttribute('aria-invalid', 'true')
  await expect(port).toHaveAttribute('aria-invalid', 'true')
  await port.fill('5000')
  await expect(page.getByTestId('local-form').getByRole('alert')).toHaveCount(0)
  await expect(port).not.toHaveAttribute('aria-invalid', 'true')
  await expect(page.getByTestId('local-error')).toBeHidden()
})

test('repository requirements follow field and picker exit and clear on correction', async ({
  page,
  apiMocks,
}) => {
  await apiMocks.get('**/api/health/', { service: 'luml-prisma', version: '0.1' })
  await apiMocks.get('**/api/repositories', [])
  await apiMocks.get('**/api/browse', { current: '/repo', parent: null, is_git: true, dirs: [] })
  await page.goto('/prisma/repos')
  await page.getByRole('button', { name: 'New Repository' }).click()
  const dialog = page.getByRole('dialog')
  const name = dialog.getByPlaceholder('my-repo')
  await name.focus()
  await dialog.getByPlaceholder('/home/user/repo').focus()
  await expect(dialog.getByText('Name is required')).toBeVisible()
  await dialog.locator('.browse-btn').click()
  const pathError = dialog.getByText('Repository path is required')
  await expect(pathError).toBeHidden()
  await name.focus()
  await expect(pathError).toBeVisible()
  await dialog.getByRole('button', { name: 'Add' }).click()
  await name.fill('example')
  await expect(dialog.getByText('Name is required')).toBeHidden()
  await expect(pathError).toBeVisible()
  await dialog.getByRole('button', { name: 'Select this' }).click()
  await expect(pathError).toBeHidden()
})

test('a shared field name prefix shows no duplicate alerts until blur', async ({ page }) => {
  await page.goto('/prompt-fusion')
  await page.getByRole('heading', { name: 'Input', exact: true }).click()
  const add = page.getByRole('button', { name: 'Add input field' })
  await add.click()
  const name = page.getByPlaceholder('Field name').last()
  await name.fill('id')
  await add.click()
  await name.fill('id')
  const inline = page.getByText('Not a unique name')
  const card = page.getByText('A card cannot contain two fields with the same name.')
  await expect(inline).toHaveCount(0)
  await expect(card).toBeHidden()
  await name.fill('ids')
  await name.blur()
  await name.fill('id')
  await expect(inline.first()).toBeVisible()
  await expect(card).toBeVisible()
  await name.fill('ids')
  await expect(inline).toHaveCount(0)
  await expect(card).toBeHidden()
})
