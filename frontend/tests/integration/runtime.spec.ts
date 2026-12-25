import { test, expect } from './fixtures/test'
import { USER_FIXTURE } from './fixtures/data'
import { writeTar } from './fixtures/snapshot-tar'

test.beforeEach(async ({ apiMocks }) => {
  await apiMocks.get('**/v1/auth/users/me', USER_FIXTURE)
  await apiMocks.get('**/v1/users/me/organizations', [])
  await apiMocks.get('**/v1/users/me/invitations', [])
})

test('a saved prompt model is unsupported without starting the Python worker', async ({
  page,
  workerMocks,
}) => {
  const manifest = {
    variant: 'pyfunc',
    producer_tags: ['dataforce.studio::prompt_optimization:v1'],
    dynamic_attributes: [{ name: 'api_key', tags: ['dataforce.studio::runtime_secret:v1'] }],
  }
  const archive = writeTar([
    { name: 'manifest.json', data: Buffer.from(JSON.stringify(manifest)) },
    { name: 'ops.json', data: Buffer.from('[]') },
    { name: 'variant_config.json', data: Buffer.from('{"pyfunc_classname":"GraphPyFunc"}') },
  ])
  await page.goto('/runtime')
  await page.locator('#model').setInputFiles({
    name: 'prompt.luml',
    mimeType: 'application/octet-stream',
    buffer: Buffer.from(archive),
  })
  await expect(page.getByText(/not supported in the browser/i)).toBeVisible()
  await expect(page.getByRole('button', { name: 'Continue' })).toBeDisabled()
  await expect(page.getByText('upload a model', { exact: true })).toBeVisible()
  expect(await workerMocks.getCalls()).toEqual([])
})

test('prompt optimization opens training without an inference menu', async ({ page }) => {
  await page.goto('/express-tasks')
  const prompt = page.locator('.card').filter({ hasText: 'Prompt Optimization' })
  await expect(prompt.getByRole('button')).toHaveCount(1)
  await prompt.getByRole('button', { name: 'Next' }).click()
  await expect(page.getByText('Select a prompt optimization strategy to continue.')).toBeVisible()
})
