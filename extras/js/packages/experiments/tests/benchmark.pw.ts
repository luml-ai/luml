import { expect, test } from '@playwright/test'

test('benchmarks the evals table on 10,000 rows and 300 columns', async ({ page }) => {
  test.slow()
  const errors: Error[] = []
  page.on('pageerror', (error) => errors.push(error))
  await page.goto('/benchmark.html')

  const viewport = page.locator('.lui-table .viewport')
  await expect(page.locator('dd')).toHaveText([/^\d+ ms$/, /^\d+\.\d FPS$/], { timeout: 45000 })
  await expect(viewport.getByRole('grid')).toHaveAttribute('aria-colcount', '300')
  expect(await viewport.evaluate((el) => el.scrollTop)).toBe(15 * 44)
  await viewport.evaluate((el) => el.scrollTo(el.scrollWidth, el.scrollHeight))
  await expect(viewport.getByText('eval-10000', { exact: true })).toBeVisible({ timeout: 30000 })
  await expect(viewport.locator('td[aria-colindex="300"]').last()).toHaveText('0.49')
  expect(errors).toEqual([])
})
