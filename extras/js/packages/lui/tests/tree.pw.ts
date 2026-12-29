import { expect, test } from '@playwright/test'

test.beforeEach(async ({ page }) => {
  await page.goto('/#controls')
})

test('expands branches independently of file selection and virtualizes their children', async ({
  page,
}) => {
  const tree = page.getByRole('tree', { name: 'Log files' })
  const folder = tree.getByRole('treeitem', { name: 'Reports' })
  const empty = tree.getByRole('treeitem', { name: 'Empty folder' })
  const file = tree.getByRole('treeitem', { name: 'Run 1.log' })
  await expect(tree.getByRole('treeitem', { name: 'Archived.log' })).toBeDisabled()
  await empty.click()
  await expect(empty).toHaveAttribute('aria-expanded', 'true')
  await expect(tree.getByRole('treeitem', { name: 'Summary.log' })).toHaveAttribute(
    'aria-selected',
    'true',
  )
  await folder.press('Enter')
  await expect(file).toHaveAttribute('aria-level', '2')
  await expect(file).toHaveAttribute('aria-setsize', '500')
  expect(await tree.getByRole('treeitem').count()).toBeLessThan(40)
  await folder.press('ArrowRight')
  await expect(file).toBeFocused()
  await file.press('Enter')
  await expect(file).toHaveAttribute('aria-selected', 'true')
  await expect(page.getByRole('strong').filter({ hasText: 'Run 1.log' })).toBeVisible()
  await folder.click()
  await expect(file).toHaveCount(0)
  await folder.click()
  await expect(file).toHaveAttribute('aria-selected', 'true')
  await tree.evaluate((element) => {
    element.scrollTop = element.scrollHeight
  })
  await expect(tree.getByRole('treeitem', { name: 'Run 500.log' })).toBeVisible()
  await expect(file).toHaveCount(0)
})

test('virtual list reports the rendered range up to the final entry', async ({ page }) => {
  const list = page.getByRole('list', { name: 'Log entries' })
  const items = list.getByRole('listitem')
  await expect(items.first()).toHaveText('Completed step 1')
  await expect(page.getByText(/Rendered 1–\d+ of 1000/)).toBeVisible()
  expect(await items.count()).toBeLessThan(20)
  await list.evaluate((element) => {
    element.scrollTop = element.scrollHeight
  })
  await expect(items.last()).toHaveText('Completed step 1000')
  await expect(items.last()).toHaveAttribute('aria-posinset', '1000')
  await expect(items.first()).not.toHaveText('Completed step 1')
  await expect(page.getByText(/Rendered \d+–1000 of 1000/)).toBeVisible()
})

test('resizes panes by dragging and clamps keyboard resizing at the configured bounds', async ({
  page,
}) => {
  const handle = page.getByRole('separator', { name: 'Resize file tree' })
  await handle.scrollIntoViewIfNeeded()
  await expect(handle).toHaveAttribute('aria-valuenow', '35')
  const bounds = (await handle.boundingBox())!
  await page.mouse.move(bounds.x + bounds.width / 2, bounds.y + 20)
  await page.mouse.down()
  await page.mouse.move(bounds.x + 100, bounds.y + 20)
  await page.mouse.up()
  expect(Number(await handle.getAttribute('aria-valuenow'))).toBeGreaterThan(35)
  await handle.press('Home')
  await expect(handle).toHaveAttribute('aria-valuenow', '20')
  await handle.press('ArrowRight')
  await expect(handle).toHaveAttribute('aria-valuenow', '30')
  await handle.press('End')
  await expect(handle).toHaveAttribute('aria-valuenow', '75')
})
