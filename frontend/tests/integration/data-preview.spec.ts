import { test, expect } from './fixtures/test'
import { USER_FIXTURE } from './fixtures/data'

test('the data preview sorts, filters and hides columns without hiding the target', async ({
  page,
  apiMocks,
}) => {
  await apiMocks.get('**/v1/auth/users/me', USER_FIXTURE)
  await apiMocks.get('**/v1/users/me/organizations', [])
  await apiMocks.get('**/v1/users/me/invitations', [])
  await page.goto('/classification')
  await page.getByRole('button', { name: 'Use sample' }).click()
  await expect(page.getByText('iris.csv')).toBeVisible()
  await page.getByRole('button', { name: /continue/i }).click()

  const table = page.getByRole('table', { name: 'Data preview' })
  const firstRow = table.getByRole('row').nth(1)
  await expect(firstRow.getByRole('cell').first()).toHaveText('5.1')
  await page.getByRole('button', { name: 'Sort', exact: true }).click()
  const sort = page.getByRole('dialog', { name: 'Sort' })
  await expect(sort.getByRole('button', { name: 'Apply' })).toBeDisabled()
  await sort.getByRole('radio', { name: 'A -> Z' }).click()
  await sort.getByRole('button', { name: 'Add sort' }).click()
  await sort.getByRole('radio', { name: 'Z -> A' }).last().click()
  await sort.getByRole('button', { name: 'Apply' }).click()
  await expect(firstRow.getByRole('cell').first()).toHaveText('4.3')

  await page.getByRole('button', { name: 'Filter', exact: true }).click()
  const filter = page.getByRole('dialog', { name: 'Filter' })
  await filter.getByPlaceholder('Column').click()
  await page.getByRole('option', { name: 'sepal.length', exact: true }).click()
  await filter.getByPlaceholder('Value').fill('5.1')
  await filter.getByRole('button', { name: 'Apply' }).click()
  await expect(firstRow.getByRole('cell').first()).toHaveText('5.1')
  await expect(firstRow.getByRole('cell').nth(1)).toHaveText('3.8')

  await page.getByRole('button', { name: 'Edit columns' }).click()
  const picker = page.getByRole('dialog', { name: 'Edit columns' })
  await expect(picker.getByRole('switch', { name: 'variety' })).toBeDisabled()
  await picker.getByRole('switch', { name: 'sepal.width' }).click()
  await picker.getByRole('button', { name: 'Apply' }).click()
  await expect(table.getByRole('columnheader', { name: 'sepal.width' })).toHaveCount(0)
  await expect(table.getByRole('columnheader', { name: 'variety' })).toBeVisible()
})
