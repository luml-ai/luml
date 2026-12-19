import { test, expect } from './fixtures/test'
import { mockCollectionsBaseline, orbitRegistryUrl } from './fixtures/collections'
import { ORG_ID } from './fixtures/data'

test.beforeEach(async ({ apiMocks, page }) => {
  await mockCollectionsBaseline(apiMocks)
  await page.goto(orbitRegistryUrl)
  await expect(page.getByText('Main Collection', { exact: true })).toBeVisible()
})

test('the organization menu opens one confirmation and cancellation keeps the current organization', async ({
  page,
}) => {
  const header = page.locator('#header')
  await header.getByRole('button', { name: 'Acme Corp', expanded: false }).click()
  await page.getByRole('button', { name: 'Leave organization' }).click()
  const confirmation = page.getByRole('alertdialog')
  await expect(confirmation).toHaveCount(1)
  await expect(confirmation).toHaveClass(/lui-confirm/)
  await confirmation.getByRole('button', { name: 'Cancel' }).click()
  await expect(confirmation).toHaveCount(0)
  await page.keyboard.press('Escape')
  await expect(header.getByRole('button', { name: 'Acme Corp', expanded: false })).toBeVisible()
  await expect(page).toHaveURL(new RegExp(ORG_ID))
})

test('the sidebar retains its width and the account menu opens settings', async ({ page }) => {
  await page.getByRole('button', { name: 'Collapse sidebar' }).click()
  await page.reload()
  await expect(page.getByRole('button', { name: 'Expand sidebar' })).toBeVisible()
  await page.getByRole('button', { name: /Owner User/ }).click()
  await page.getByRole('button', { name: 'Account', exact: true }).click()
  const settings = page.getByRole('dialog', { name: /account settings/i })
  await expect(settings).toBeVisible()
  await page.keyboard.press('Escape')
  await expect(settings).toBeHidden()
  await expect(page.getByText('Log out')).toBeHidden()
})
