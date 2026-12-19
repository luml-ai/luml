import { expect, test } from '@playwright/test'

test.beforeEach(async ({ page }) => {
  await page.goto('/#controls')
})

test('links breadcrumb ancestors and identifies the current page', async ({ page }) => {
  const trail = page.getByRole('navigation', { name: 'Breadcrumb' })
  await expect(trail.getByRole('link')).toHaveAttribute('href', '#controls')
  await expect(trail.locator('[aria-current="page"]')).toHaveText('Navigation')
})

test('navigates tabs by keyboard, skipping disabled items and showing the selected panel', async ({
  page,
}) => {
  const list = page.getByRole('tablist', { name: 'Experiment' })
  await expect(list.getByRole('tab', { name: 'Charts' })).toBeDisabled()
  await list.getByRole('tab', { name: 'Overview' }).press('ArrowRight')
  await expect(list.getByRole('tab', { name: 'Metrics' })).toHaveAttribute('aria-selected', 'true')
  await expect(page.getByRole('tabpanel', { name: 'Metrics' })).toHaveText('Accuracy 92%')
  await expect(page.getByRole('tabpanel', { name: 'Overview' })).toBeHidden()
})

test('tab list and panel follow the active theme', async ({ page }) => {
  const list = page.getByRole('tablist', { name: 'Experiment' })
  const panel = page.getByRole('tabpanel', { name: 'Overview' })
  const light = await list.evaluate((element) => getComputedStyle(element).backgroundColor)
  await page.getByRole('switch', { name: 'Dark theme' }).click()
  for (const surface of [list, panel]) {
    await expect(surface).not.toHaveCSS('background-color', light)
    await expect(surface).toHaveCSS('background-color', 'rgb(10, 10, 10)')
  }
})

test('keeps multiple accordion panels open and collapses each independently', async ({ page }) => {
  const params = page.getByRole('button', { name: 'Parameters' })
  await params.press('ArrowDown')
  const artifacts = page.getByRole('button', { name: 'Artifacts' })
  await expect(artifacts).toBeFocused()
  await artifacts.press('Enter')
  await expect(page.getByRole('region', { name: 'Artifacts' })).toHaveText('model.json')
  await expect(params).toHaveAttribute('aria-expanded', 'true')
  await params.click()
  await expect(params).toHaveAttribute('aria-expanded', 'false')
  await expect(artifacts).toHaveAttribute('aria-expanded', 'true')
})

test('changes steps from panel actions and keyboard triggers', async ({ page }) => {
  const setup = page.getByRole('group', { name: 'Training setup' })
  await expect(setup.getByRole('button', { name: 'Results' })).toBeDisabled()
  await setup.getByRole('button', { name: 'Continue to training' }).click()
  const training = setup.getByRole('button', { name: 'Training', exact: true })
  await expect(training).toHaveAttribute('aria-current', 'step')
  await training.press('ArrowLeft')
  await page.keyboard.press('Enter')
  await expect(setup.getByRole('button', { name: 'Data', exact: true })).toHaveAttribute(
    'aria-current',
    'step',
  )
})

test('paginates by record offset and stops at both ends of a partial last page', async ({
  page,
}) => {
  const nav = page.getByRole('navigation', { name: 'Run pages' })
  await expect(nav.getByRole('button', { name: 'Previous Page' })).toBeDisabled()
  await nav.getByRole('button', { name: 'Next Page' }).click()
  await expect(page.getByText('Runs 11–20 of 117')).toBeVisible()
  await nav.getByRole('button', { name: 'Last Page' }).click()
  await expect(nav.getByRole('button', { name: 'Page 12' })).toHaveAttribute('aria-current', 'page')
  await expect(nav.getByRole('button', { name: 'Next Page' })).toBeDisabled()
  await expect(page.getByText('Runs 111–117 of 117')).toBeVisible()
})
