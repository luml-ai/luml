import { expect, test } from '@playwright/test'

test.beforeEach(async ({ page }) => {
  await page.goto('/')
  await page.getByRole('link', { name: 'Component gallery' }).click()
})

test('dialog traps focus, ignores the mask and restores focus on Escape', async ({ page }) => {
  const trigger = page.getByRole('button', { name: 'Open dialog' })
  await trigger.click()
  const dialog = page.getByRole('dialog', { name: 'Eval details' })
  await expect(dialog).toBeVisible()
  await page.mouse.click(10, 10)
  await expect(dialog).toBeVisible()
  await dialog.getByRole('button', { name: 'Done' }).press('Tab')
  await expect(dialog.getByRole('button', { name: 'Close' })).toBeFocused()
  await page.keyboard.press('Escape')
  await expect(dialog).toBeHidden()
  await expect(trigger).toBeFocused()
})

test('drawer keeps the page interactive and supports header and footer actions', async ({
  page,
}) => {
  await page.getByRole('button', { name: 'Open drawer' }).click()
  const panel = page.getByRole('dialog', { name: 'Trace details' })
  await expect(panel).toBeVisible()
  await panel.getByRole('button', { name: 'Done' }).click({ trial: true })
  const box = (await panel.boundingBox())!
  expect(box.width).toBe(420)
  expect(box.x).toBeGreaterThan(page.viewportSize()!.width / 2)
  await page.mouse.click(10, 10)
  await expect(panel).toBeVisible()
  await panel.getByRole('button', { name: 'Done' }).click()
  await expect(panel).toBeHidden()
  await page.setViewportSize({ width: 375, height: 640 })
  await page.getByRole('button', { name: 'Open drawer' }).click()
  await expect(panel).toBeInViewport({ ratio: 1 })
  await panel.getByRole('button', { name: 'Close' }).click()
  await expect(panel).toBeHidden()
})

test('each confirmation has one outcome and uses the active theme', async ({ page }) => {
  const trigger = page.getByRole('button', { name: 'Request confirmation' })
  const confirm = page.getByRole('alertdialog', { name: 'Archive eval?' })
  await trigger.click()
  await expect(confirm).toHaveCount(1)
  await expect(confirm).toHaveAccessibleDescription('You can restore this eval later.')
  const light = await confirm.evaluate((el) => getComputedStyle(el).backgroundColor)
  expect(light).not.toBe('rgba(0, 0, 0, 0)')
  await confirm.getByRole('button', { name: 'Cancel' }).click()
  await expect(confirm).toBeHidden()
  await expect(page.getByText('Cancelled', { exact: true })).toBeVisible()
  await page.getByRole('switch', { name: 'Dark theme' }).click()
  await trigger.click()
  await expect(confirm).not.toHaveCSS('background-color', light)
  await page.keyboard.press('Escape')
  await expect(page.getByText('Dismissed', { exact: true })).toBeVisible()
  await trigger.click()
  await confirm.getByRole('button', { name: 'Archive', exact: true }).click()
  await expect(confirm).toBeHidden()
  await expect(page.getByText('Eval archived', { exact: true })).toBeVisible()
})

test('timed toasts stack and dismiss independently', async ({ page }) => {
  await page.getByRole('switch', { name: 'Dark theme' }).click()
  await page.clock.install()
  const show = page.getByRole('button', { name: 'Show toast' })
  await show.click()
  await show.click()
  const notifications = page.getByRole('region', { name: /Notifications/ })
  await expect(notifications.getByText('Export ready')).toHaveCount(2)
  await expect(notifications.getByRole('listitem').first()).toHaveCSS(
    'backdrop-filter',
    'blur(10px)',
  )
  await notifications.getByRole('button', { name: 'Dismiss notification' }).first().click()
  await expect(notifications.getByText('Export ready')).toHaveCount(1)
  await show.hover()
  await show.focus()
  await page.clock.fastForward(4000)
  await expect(notifications.getByText('Export ready')).toHaveCount(0)
})

test('tooltip describes the trigger on hover and focus and dismisses on Escape', async ({
  page,
}) => {
  const button = page.getByRole('button', { name: 'Show toast' })
  const tooltip = page.getByRole('tooltip')
  await button.hover()
  await expect(button).toHaveAccessibleDescription('Preview a notification')
  expect((await tooltip.boundingBox())!.y).toBeLessThan((await button.boundingBox())!.y)
  await page.keyboard.press('Escape')
  await expect(tooltip).toBeHidden()
  await expect(button).not.toHaveAttribute('aria-describedby')
  await page.mouse.move(0, 0)
  await button.focus()
  await expect(tooltip).toBeVisible()
  await button.press('Tab')
  await expect(tooltip).toBeHidden()
})

test('dragging by the header stays in bounds and reopening recenters the dialog', async ({
  page,
}) => {
  const trigger = page.getByRole('button', { name: 'Open dialog' })
  const panel = page.getByRole('dialog', { name: 'Eval details' })
  await trigger.click()
  const origin = (await panel.boundingBox())!
  await panel.getByRole('heading').hover()
  await page.mouse.down()
  await page.mouse.move(0, 0)
  await page.mouse.up()
  await page.mouse.move(100, 100)
  await expect.poll(async () => (await panel.boundingBox())!.x).toBeCloseTo(0, 0)
  await page.keyboard.press('Escape')
  await trigger.click()
  await expect(panel).toBeVisible()
  expect((await panel.boundingBox())!.x).toBeCloseTo(origin.x)
})
