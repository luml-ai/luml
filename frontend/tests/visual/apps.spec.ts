import { readFileSync } from 'node:fs'
import { fileURLToPath } from 'node:url'
import type { Request } from '@playwright/test'
import type { ApiMocks } from '../integration/fixtures/api-mocks'
import { test, expect } from '../integration/fixtures/test'
import { mockCollectionsBaseline, orbitRegistryUrl } from '../integration/fixtures/collections'
import {
  ARTIFACT_ID,
  COLLECTION_ID,
  USER_FIXTURE,
  makeArtifact,
  makeExtendedCollection,
} from '../integration/fixtures/data'
import { indexTar } from '../integration/fixtures/snapshot-tar'
import { WEBWORKER_ROUTES_ENUM } from '../../src/lib/data-processing/interfaces'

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

  test('only visited forecast cells show missing values', async ({
    page,
    apiMocks,
    workerMocks,
  }) => {
    await page.clock.install({ time: fixedTime })
    await mockCollectionsBaseline(apiMocks)
    const actuals = Array.from({ length: 30 }, (_, index) => ({
      date: new Date(Date.UTC(2023, 7 + index, 1)).toISOString().slice(0, 10),
      value: index,
    }))
    await workerMocks.onRoute(WEBWORKER_ROUTES_ENUM.FORECASTING_TRAIN, {
      status: 'success',
      model_id: 'sales',
      model: {},
      test_metrics: { SC_SCORE: 0.9 },
      model_config: {
        frequency: 'month',
        date_col: 'date',
        target_col: 'sales',
        known_future_cols: ['promo'],
        series: {},
        min_history: 12,
        aggregation: 'mean',
      },
      chart: { split_date: null, series: { sales: { actuals } } },
    })
    await page.goto('/forecasting')
    await page.locator('input[type=file]').setInputFiles({
      name: 'sales.csv',
      mimeType: 'text/csv',
      buffer: Buffer.from(
        ['date,sales,promo', ...actuals.map(({ date, value }) => `${date},${value},0`)].join('\n'),
      ),
    })
    await page.getByTestId('forecasting-continue').click()
    for (const action of ['Set as auxiliary', 'Mark as known-future']) {
      await page.getByTestId('forecast-menu-promo').click()
      await page.getByRole('menuitem', { name: action }).click()
    }
    await page.getByTestId('forecasting-train').click()
    await page.getByRole('button', { name: 'Choose date' }).click()
    await page.getByRole('button', { name: /March 16, 2026/ }).click()
    const cells = page.locator('input[type=number]')
    await expect(cells).toHaveCount(2)
    const border = await cells.first().evaluate((cell) => getComputedStyle(cell).borderColor)
    await cells.first().focus()
    await cells.last().focus()
    await expect(cells.first()).not.toHaveCSS('border-color', border)
    await expect(cells.last()).toHaveCSS('border-color', border)
    await expect(page.getByRole('table').filter({ has: cells })).toHaveScreenshot(
      'forecast-cells.png',
    )
    await cells.first().fill('0')
    await expect(cells.first()).toHaveCSS('border-color', border)
    await expect(page.getByTestId('run-forecast')).toBeDisabled()
  })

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

  test('lineage zoom follows the theme', async ({ page, apiMocks, colorScheme }) => {
    await page.clock.setFixedTime(fixedTime)
    await mockCollectionsBaseline(apiMocks)
    const artifact = makeArtifact()
    await apiMocks.get(`**/collections/${COLLECTION_ID}`, makeExtendedCollection())
    await apiMocks.get(`**/artifacts/${ARTIFACT_ID}`, artifact)
    await apiMocks.get(`**/orbits/*/artifacts/${ARTIFACT_ID}/lineage`, {
      nodes: [
        { ...artifact, artifact_id: artifact.id, data: artifact, x: 0, y: 0, is_deleted: false },
      ],
      edges: [],
      focal_artifact_id: artifact.id,
      truncated: false,
    })
    await page.goto(
      `${orbitRegistryUrl}/collection/${COLLECTION_ID}/artifacts/${ARTIFACT_ID}/lineage`,
    )
    await expect(page.getByText(/No lineage recorded yet/)).toBeVisible()
    const zoom = page.getByRole('spinbutton')
    await expect(zoom).toHaveValue('100')
    await expect(zoom).toHaveCSS('color-scheme', colorScheme ?? 'light')
    const [text, background] = await zoom.evaluate((input) => {
      const style = getComputedStyle(input)
      return [style.color, style.backgroundColor].map((color) => Number(color.match(/\d+/)?.[0]))
    })
    expect(colorScheme === 'dark' ? text - background : background - text).toBeGreaterThan(128)
    await expect(page).toHaveScreenshot('platform-lineage.png')
  })

  test('account label stays at 14px on mobile', async ({ page, apiMocks }) => {
    await page.setViewportSize({ width: 768, height: 900 })
    await mockCollectionsBaseline(apiMocks)
    await page.goto(orbitRegistryUrl)
    const label = page.getByRole('banner').getByText(USER_FIXTURE.full_name, { exact: true })
    await expect(label).toBeVisible()
    await expect(label).toHaveCSS('font-size', '14px')
    await expect(label).toHaveScreenshot('platform-account-mobile.png')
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
    await expect(page.getByRole('option', { name: 'Skill' })).toBeVisible()
    await expect(page).toHaveScreenshot('platform-collection-form.png')
  })
})

test.describe('Flow', () => {
  test.use({ baseURL: 'http://127.0.0.1:4192' })

  test('closing the focused notebook name leaves a fresh dialog on reopen', async ({
    page,
    apiMocks,
  }) => {
    await apiMocks.post('**/api/flow/rpc', {
      result: {
        directory: '/runs',
        flows: [],
        folders: [],
        files: [],
        next_offset: null,
        total: 0,
      },
    })
    await page.goto('/workspaces?token=fixture')
    const create = page.getByRole('button', { name: 'New notebook' })
    await create.click()
    const name = page.getByPlaceholder('Name your notebook')
    await name.focus()
    await name.press('Escape')
    await expect(name).toBeHidden()
    await create.click()
    await expect(name).toBeVisible()
    await expect(name).not.toHaveAttribute('aria-invalid', 'true')
    await expect(page.getByText('Name is required')).toBeHidden()
    await name.focus()
    await name.blur()
    await expect(page.getByText('Name is required')).toBeVisible()
  })

  test('closing the focused API key field leaves a fresh dialog on reopen', async ({
    page,
    apiMocks,
  }) => {
    await apiMocks.get('**/api/auth/status', { has_key: false })
    await apiMocks.get('**/api/groups?*', { items: [], cursor: null })
    await page.goto('/')
    const connect = page.getByRole('button', { name: 'Connect to LUML' })
    await connect.click()
    const key = page.getByPlaceholder('Enter api key')
    await key.focus()
    await key.press('Escape')
    await expect(key).toBeHidden()
    await connect.click()
    await expect(key).toBeVisible()
    await expect(key).not.toHaveAttribute('aria-invalid', 'true')
    await expect(page.getByText('API key is required')).toBeHidden()
  })

  test('validates the launch link after blur and as it is corrected', async ({ page, apiMocks }) => {
    await apiMocks.get('**/api/groups?*', { status: 401 })
    await page.goto('/')
    const dialog = page.getByRole('dialog', { name: 'Open this Flow' })
    const input = dialog.getByRole('textbox')
    const error = dialog.getByRole('alert')
    await input.fill('invalid link')
    await expect(error).toBeHidden()
    await input.blur()
    await expect(error).toContainText('Paste the whole link')
    await expect(dialog).toHaveScreenshot('flow-launch-error.png')
    await input.fill('#session-token=example')
    await expect(error).toBeHidden()
    await input.clear()
    await expect(error).toBeVisible()
  })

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

  const models = [
    { id: 'baseline', name: 'rag-v2' },
    { id: 'rerank', name: 'rag-v3-rerank' },
  ]

  async function mockComparison(apiMocks: ApiMocks): Promise<void> {
    for (const model of models) await apiMocks.get(`**/api/experiments/${model.id}`, model)
    await apiMocks.get('**/experiments/*/metric-catalog?order=logged', {
      revision: 1,
      bucket_min_level: null,
      bucket_max_level: null,
      metrics: [],
      skipped_rows: 0,
    })
    await apiMocks.get('**/experiments/*/evals/dataset-ids', ['validation'])
    await apiMocks.get('**/experiments/*/evals/typed-columns?*', {
      inputs: [{ name: 'question', type: 'string' }],
      outputs: [{ name: 'answer', type: 'string' }],
      scores: [],
      refs: [],
      metadata: [],
      annotations_feedback: [],
      annotations_expectations: [],
    })
    await apiMocks.get('**/experiments/*/evals/average-scores?*', {})
    await apiMocks.get('**/experiments/*/evals/annotations/summary?*', {
      feedback: [],
      expectations: [],
    })
  }

  test('comparison fits a model first seen on a later page', async ({ page, apiMocks }) => {
    await mockComparison(apiMocks)
    const items = Array.from({ length: 33 }, (_, index) => ({
      experiment_id: index < 32 ? 'baseline' : 'rerank',
      id: 'eval-' + (index + 1),
      dataset_id: 'validation',
      inputs: { question: 'Question ' + index },
      outputs: { answer: 'Answer ' + index },
    }))
    await apiMocks.get('**/experiments/evals/compare?*', (request: Request) =>
      new URL(request.url()).searchParams.get('cursor') === 'next'
        ? { items: items.slice(20), cursor: null }
        : { items: items.slice(0, 20), cursor: 'next' },
    )
    await page.goto('/experiments/comparison?ids=baseline&ids=rerank')
    const grid = page.getByRole('grid', { name: 'Evals: validation' })
    await expect(grid.getByText('eval-1', { exact: true })).toBeVisible()
    const viewport = grid.locator('..')
    await viewport.evaluate((view) => (view.scrollTop = view.scrollHeight))
    await expect(grid.getByText('eval-21', { exact: true })).toBeVisible()
    await viewport.evaluate((view) => (view.scrollTop = view.scrollHeight))
    const name = grid.getByText('rag-v3-rerank', { exact: true })
    await expect(name).toBeInViewport()
    await page.evaluate(() => document.fonts.ready)
    expect(await name.evaluate((cell) => cell.scrollWidth <= cell.clientWidth)).toBe(true)
  })

  test('comparison fits model names and stripes whole evals', async ({ page, apiMocks }) => {
    await mockComparison(apiMocks)
    await apiMocks.get('**/experiments/evals/compare?*', {
      items: ['France', 'Japan', 'Canada'].flatMap((country, index) =>
        models.map((model) => ({
          experiment_id: model.id,
          id: 'eval-' + (index + 1),
          dataset_id: 'validation',
          inputs: { question: 'What is the capital of ' + country + '?' },
          outputs: { answer: ['Paris', 'Tokyo', 'Ottawa'][index] },
        })),
      ),
      cursor: null,
    })
    await page.goto('/experiments/comparison?ids=baseline&ids=rerank')
    const grid = page.getByRole('grid', { name: 'Evals: validation' })
    const name = grid.getByText('rag-v3-rerank', { exact: true }).first()
    await expect(name).toBeVisible()
    await expect(page.getByText(/The experiment could not be read/)).toHaveCount(0)
    await page.evaluate(() => document.fonts.ready)
    expect(await name.evaluate((cell) => cell.scrollWidth <= cell.clientWidth)).toBe(true)
    const readShades = (): Promise<number[]> =>
      grid.locator('td[aria-colindex="2"]').evaluateAll((cells) => {
        const ctx = document.createElement('canvas').getContext('2d')
        if (!ctx) throw new Error('Cannot measure row colors')
        return cells.map((cell) => {
          ctx.fillStyle = getComputedStyle(cell).backgroundColor
          ctx.fillRect(0, 0, 1, 1)
          return ctx.getImageData(0, 0, 1, 1).data[0]
        })
      })
    const shades = await readShades()
    const [first, , second] = shades
    expect(shades).toEqual([first, first, second, second, first, first])
    expect(Math.abs(first - second)).toBeGreaterThanOrEqual(10)
    await expect(page).toHaveScreenshot('flow-comparison.png')
    for (const id of ['eval-1', 'eval-2']) {
      await grid.getByRole('gridcell', { name: id }).hover()
      const [a, b, c, d] = await readShades()
      expect(a).toBe(b)
      expect(c).toBe(d)
      expect(Math.abs(a - c)).toBeGreaterThanOrEqual(10)
      await expect(grid).toHaveScreenshot(`flow-comparison-hover-${id}.png`)
    }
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

    test('trace details stay visible until the drawer finishes closing', async ({ page }) => {
      await page.getByRole('tab', { name: 'Traces' }).click()
      await page.getByRole('button', { name: 'trace-1' }).click()
      const drawer = page.getByRole('dialog', { name: 'Trace details' })
      const span = drawer.getByRole('heading', { level: 4 }).first()
      await expect(span).toBeVisible()
      const name = await span.innerText()
      await page.addStyleTag({
        content: '[role="dialog"][data-state="closed"] { animation-play-state: paused !important }',
      })
      await drawer.getByRole('button', { name: 'Close', exact: true }).click()
      await expect(drawer).toHaveAttribute('data-state', 'closed')
      await expect(span).toHaveText(name)
      await drawer.evaluate((el) => el.getAnimations().forEach((animation) => animation.finish()))
      await expect(drawer).toHaveCount(0)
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
