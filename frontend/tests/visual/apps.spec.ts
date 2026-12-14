import { readFileSync } from 'node:fs'
import { fileURLToPath } from 'node:url'
import { test, expect } from '../integration/fixtures/test'
import { mockCollectionsBaseline, orbitRegistryUrl } from '../integration/fixtures/collections'
import { indexTar } from '../integration/fixtures/snapshot-tar'

const fixedTime = new Date('2026-03-16T12:00:00Z')
const inter = readFileSync(
  new URL(import.meta.resolve('@fontsource-variable/inter/files/inter-latin-wght-normal.woff2')),
  'base64',
)

test.beforeEach(async ({ page, colorScheme }) => {
  await page.route(
    (url) => url.hostname !== '127.0.0.1',
    (route) => route.abort(),
  )
  await page.addInitScript((theme) => localStorage.setItem('theme', theme), colorScheme ?? 'light')
  await page.route('https://fonts.googleapis.com/**', (route) =>
    route.fulfill({
      contentType: 'text/css',
      body: `@font-face { font-family: Inter; font-weight: 100 900; src: url(data:font/woff2;base64,${inter}) format('woff2'); }`,
    }),
  )
  for (const file of ['style.css', 'theme-default.css']) {
    await page.route(`https://cdn.jsdelivr.net/npm/@vue-flow/core@*/dist/${file}`, (route) =>
      route.fulfill({ path: fileURLToPath(import.meta.resolve(`@vue-flow/core/dist/${file}`)) }),
    )
  }
})

test.describe('Platform', () => {
  test.use({ baseURL: 'http://127.0.0.1:4191' })

  test('sign-in validation', async ({ page, apiMocks }) => {
    await apiMocks.get('**/v1/auth/users/me', {
      status: 401,
      body: { detail: 'Not authenticated' },
    })
    await apiMocks.post('**/v1/auth/refresh', {
      status: 401,
      body: { detail: 'Not authenticated' },
    })
    await apiMocks.post('**/v1/auth/logout', {})
    await page.goto('/sign-in')
    await page.getByRole('button', { name: 'Sign in', exact: true }).click()
    await expect(page.getByText('Email is incorrect')).toBeVisible()
    await expect(page.getByText('Password must be between 8 and 128 characters')).toBeVisible()
    await expect(page).toHaveScreenshot('platform-sign-in.png')
  })

  test('registry and collection form', async ({ page, apiMocks }) => {
    await page.clock.install({ time: fixedTime })
    await mockCollectionsBaseline(apiMocks)
    await apiMocks.get('https://api.github.com/repos/luml-ai/luml', { stargazers_count: 294 })
    await page.goto(orbitRegistryUrl)
    await expect(page.getByText('Main Collection', { exact: true })).toBeVisible()
    await expect.soft(page).toHaveScreenshot('platform-registry.png')

    await page.getByRole('button', { name: /Create collection/i }).click()
    await page.getByRole('dialog').getByLabel('Name').fill('Training data')
    await page.getByRole('dialog').getByRole('combobox', { name: 'Type' }).click()
    await expect(page.getByRole('option', { name: 'Dataset' })).toBeVisible()
    await expect(page).toHaveScreenshot('platform-collection-form.png')
  })
})

test.describe('Flow', () => {
  test.use({ baseURL: 'http://127.0.0.1:4192' })

  test('experiment groups', async ({ page, apiMocks }) => {
    await apiMocks.get('**/api/groups?*', {
      items: [
        {
          id: 'group-1',
          name: 'Forecasting',
          description: 'Weekly demand forecasts',
          created_at: '2026-02-01T10:00:00Z',
          last_modified: '2026-03-10T12:30:00Z',
          tags: ['baseline', 'weekly'],
        },
      ],
      cursor: null,
    })
    await page.goto('/')
    await expect(page.getByText('Forecasting', { exact: true })).toBeVisible()
    await expect(page).toHaveScreenshot('flow-groups.png')
  })

  test.describe('experiment archive', () => {
    const archive = readFileSync(
      new URL('../../../lumlflow/frontend/tests/fixtures/run.luml', import.meta.url),
    )
    const index = indexTar(archive)
    const files = Object.entries(index).map(([name, [, size]]) => ({ name, size }))
    const [offset, size] = index['manifest.json']
    const manifest = JSON.parse(archive.toString('utf8', offset, offset + size))

    test.beforeEach(async ({ page, apiMocks }) => {
      await apiMocks.post('**/api/flow/rpc', { result: { kind: 'experiment', manifest, files } })
      await apiMocks.post('**/api/flow/file?*', { signature: 'fixture', expires: 2000000000 })
      await page.route('**/api/flow/file/entry?*', async (route) => {
        const request = route.request()
        const name = new URL(request.url()).searchParams.get('name')
        if (!name || !Object.hasOwn(index, name)) return route.fulfill({ status: 404 })
        const [offset, size] = index[name]
        const body = archive.subarray(offset, offset + size)
        const range = request.headers().range
        if (!range) return route.fulfill({ body })
        const [start, end] = range.slice(6).split('-').map(Number)
        await route.fulfill({
          status: 206,
          headers: { 'Content-Range': `bytes ${start}-${end}/${size}` },
          body: body.subarray(start, end + 1),
        })
      })

      await page.goto('/workspaces/experiment?file=/runs/run.luml&token=fixture')
      await expect(page.getByText('learning_rate')).toBeVisible()
    })

    test('overview', async ({ page }) => {
      await expect(page).toHaveScreenshot('flow-overview.png')
    })

    test('traces', async ({ page }) => {
      await page.getByRole('tab', { name: 'Traces' }).click()
      await expect(page.getByText('trace-1')).toBeVisible()
      await expect(page).toHaveScreenshot('experiments-traces.png')

      await page.getByRole('button', { name: 'Edit columns' }).click()
      await page.getByRole('switch', { name: 'state' }).click()
      await page.getByRole('button', { name: 'Apply' }).click()
      await expect(page.getByRole('columnheader', { name: 'state' })).toHaveCount(0)

      await page.getByRole('button', { name: 'Filters' }).click()
      const filters = page.getByRole('dialog', { name: 'Filters' })
      await filters.getByRole('button', { name: 'Apply' }).click()
      const field = filters.getByRole('combobox', { name: 'Field' })
      await expect(field).toHaveAttribute('aria-invalid', 'true')
      await field.click()
      await page.getByRole('option', { name: 'span_count' }).click()
      await filters.getByRole('combobox', { name: 'Operator' }).click()
      await page.getByRole('option', { name: '>', exact: true }).click()
      await filters.getByPlaceholder('Put value').fill('1')
      await filters.getByRole('button', { name: 'Apply' }).click()
      await expect(page.getByText('No traces found...')).toBeVisible()
      await page.getByRole('button', { name: 'Filters' }).click()
      await filters.getByRole('button', { name: 'Clear all' }).click()
      await expect(page.getByText('trace-1')).toBeVisible()
    })

    test('evals', async ({ page }) => {
      await page.getByRole('tab', { name: 'Evals' }).click()
      await expect(page.getByRole('heading', { name: 'validation' })).toBeVisible()
      await expect(page.getByText('eval-1', { exact: true })).toBeVisible()
      await expect(page.getByText('1.000', { exact: true })).toBeVisible()
      await expect(page).toHaveScreenshot('experiments-evals.png')
    })

    test('attachments', async ({ page }) => {
      await page.getByRole('tab', { name: 'Attachments' }).click()
      await page.getByText('notes.txt', { exact: true }).click()
      await expect(page.getByText('Recorded in the archive')).toBeVisible()
      await expect(page).toHaveScreenshot('attachments-preview.png')
    })
  })
})

test('Monitoring overview and data quality', async ({ page, colorScheme }) => {
  await page.clock.setFixedTime(fixedTime)
  await page.goto(`http://127.0.0.1:4193/?theme=${colorScheme}`)
  await expect(page.getByRole('heading', { name: 'Top drifted features' })).toBeVisible()
  await expect.soft(page).toHaveScreenshot('monitoring-overview.png', { fullPage: true })

  await page.getByRole('tab', { name: 'Data quality' }).click()
  await expect(page.getByRole('button', { name: 'Inspect age' })).toBeVisible()
  await expect(page).toHaveScreenshot('monitoring-data-quality.png', { fullPage: true })
})
