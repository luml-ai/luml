import { expect, test } from '@playwright/test'

test('benchmarks both evals tables on the same 10,000 rows and 300 columns', async ({ page }) => {
  test.slow()
  const errors: Error[] = []
  page.on('pageerror', (error) => errors.push(error))
  await page.goto('/benchmark.html')

  const prime = page.locator('.p-virtualscroller')
  const lui = page.locator('.lui-table .viewport')
  for (const name of ['PrimeVue', 'lui']) {
    const panel = page.locator('section').filter({ has: page.getByRole('heading', { name }) })
    await expect(panel.locator('dd')).toHaveText([/^\d+ ms$/, /^\d+\.\d FPS$/], { timeout: 45000 })
  }
  const left = (await prime.boundingBox())!
  const right = (await lui.boundingBox())!
  expect(left.x + left.width).toBeLessThan(right.x)
  expect(left.y).toBeLessThan(right.y + right.height)
  expect(right.y).toBeLessThan(left.y + left.height)
  await expect(prime.locator('tbody tr').first().locator('td')).toHaveCount(300)
  await expect(lui.getByRole('grid')).toHaveAttribute('aria-colcount', '300')

  for (const viewport of [prime, lui]) {
    expect(await viewport.evaluate((el) => el.scrollTop)).toBe(15 * 44)
    await viewport.evaluate((el) => el.scrollTo(el.scrollWidth, el.scrollHeight))
    await expect(viewport.getByText('eval-10000', { exact: true })).toBeVisible({ timeout: 30000 })
  }
  const lastScore = await prime.locator('tbody tr').last().locator('td').last().innerText()
  expect(lastScore).toMatch(/^\d+(\.\d+)?$/)
  await expect(lui.locator('td[aria-colindex="300"]').last()).toHaveText(lastScore)
  expect(errors).toEqual([])
})
