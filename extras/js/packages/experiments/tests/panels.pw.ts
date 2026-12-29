import { expect, test } from '@playwright/test'

test('opens the metric picker from the panel menu, then returns to chart actions', async ({
  page,
}) => {
  await page.goto('/tests/panels.html')
  const trigger = page.getByRole('button', { name: 'Panel menu' })
  await trigger.click()
  await page.getByRole('menuitem', { name: 'Add metric…' }).click()
  const search = page.getByPlaceholder('Search metrics')
  await expect(search).toBeFocused()
  await expect(page.getByRole('checkbox', { name: 'loss' })).toHaveCount(0)
  await search.fill('ACCU')
  await expect(page.getByRole('checkbox')).toHaveCount(1)
  await page.getByRole('checkbox', { name: 'accuracy' }).click()
  await expect(page.getByRole('status')).toHaveText('loss: accuracy')
  await page.keyboard.press('Escape')
  await expect(search).toBeHidden()
  await trigger.click()
  await page.getByRole('menuitem', { name: 'Export CSV' }).click()
  await expect(page.getByRole('status')).toHaveText('csv')
})
