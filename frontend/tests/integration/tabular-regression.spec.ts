import { test, expect } from './fixtures/test'
import { USER_FIXTURE } from './fixtures/data'
import {
  makeRegressionTrainingResult,
  makeTrainingError,
} from './fixtures/worker-fixtures'
import { WEBWORKER_ROUTES_ENUM } from '../../src/lib/data-processing/interfaces'

const PAGE_URL = '/regression'

test.describe('Tabular Regression', () => {
  test.beforeEach(async ({ apiMocks }) => {
    await apiMocks.get('**/v1/auth/users/me', USER_FIXTURE)
    await apiMocks.get('**/v1/users/me/organizations', [])
    await apiMocks.get('**/v1/users/me/invitations', [])
  })

  test('happy path: upload sample → train → see dashboard', async ({
    page,
    workerMocks,
  }) => {
    await workerMocks.onRoute(
      WEBWORKER_ROUTES_ENUM.TABULAR_TRAIN,
      makeRegressionTrainingResult(),
    )

    await page.goto(PAGE_URL)

    await expect(
      page.getByRole('heading', { name: /upload your data/i }),
    ).toBeVisible({ timeout: 15000 })

    await page.getByRole('button', { name: /use sample/i }).click()
    
    await expect(page.getByText(/insurance\.csv/i)).toBeVisible({ timeout: 10000 })
    await page.getByRole('button', { name: /continue/i }).click()
    await page.getByRole('button', { name: /continue/i }).click()

    await expect(
      page.getByRole('heading', { name: /model evaluation dashboard/i }),
    ).toBeVisible({ timeout: 15000 })

    await expect(page.getByRole('heading', { name: /top 5 features/i })).toBeVisible()
    await expect(page.getByRole('columnheader', { name: 'feature_a' })).toBeVisible()
    await expect(page.getByRole('columnheader', { name: 'Prediction' })).toBeVisible()

    const calls = await workerMocks.getCalls()
    expect(calls).toEqual(
      expect.arrayContaining([
        expect.objectContaining({
          route: WEBWORKER_ROUTES_ENUM.TABULAR_TRAIN,
          data: {
            task: 'tabular_regression',
            target: 'charges',
            columns: ['age', 'sex', 'bmi', 'children', 'smoker', 'region', 'charges'],
            data: expect.any(Object),
            preset: 'balanced',
            groups: [],
          },
        }),
      ]),
    )
  })

  test('drops the Best time limit on switching to Fast and reports training errors', async ({
    page,
    workerMocks,
  }) => {
    await workerMocks.onRoute(
      WEBWORKER_ROUTES_ENUM.TABULAR_TRAIN,
      makeTrainingError('Numerical target required'),
    )

    await page.goto(PAGE_URL)
    await page.getByRole('button', { name: /use sample/i }).click()
    await expect(page.getByText(/insurance\.csv/i)).toBeVisible({ timeout: 10000 })
    await page.getByRole('button', { name: /continue/i }).click()
    await page.getByRole('button', { name: 'Best' }).click()
    const limit = page.getByRole('spinbutton', { name: /approximate time limit/i })
    await limit.fill('10')
    await page.getByRole('button', { name: 'Fast' }).click()
    await expect(limit).toHaveCount(0)
    await page.getByRole('button', { name: /continue/i }).click()

    await expect(page.getByText(/numerical target required/i)).toBeVisible({
      timeout: 10000,
    })
    expect(await workerMocks.getCalls()).toContainEqual(
      expect.objectContaining({
        route: WEBWORKER_ROUTES_ENUM.TABULAR_TRAIN,
        data: {
          task: 'tabular_regression',
          target: 'charges',
          columns: ['age', 'sex', 'bmi', 'children', 'smoker', 'region', 'charges'],
          data: expect.any(Object),
          preset: 'fast',
          groups: [],
        },
      }),
    )
  })

  test('requires a limit for Best and uses groups only for training', async ({
    page,
    workerMocks,
  }) => {
    await workerMocks.onRoute(
      WEBWORKER_ROUTES_ENUM.TABULAR_TRAIN,
      makeRegressionTrainingResult(),
    )

    await page.goto(PAGE_URL)
    await page.getByRole('button', { name: /use sample/i }).click()
    await expect(page.getByText(/insurance\.csv/i)).toBeVisible({ timeout: 10000 })
    const next = page.getByRole('button', { name: /continue/i })
    await next.click()
    await expect(page.getByRole('button', { name: 'Balanced', pressed: true })).toBeVisible()
    await page.getByRole('button', { name: 'Best' }).click()
    await expect(next).toBeDisabled()
    const limit = page.getByRole('spinbutton', { name: /approximate time limit \(seconds\)/i })
    await limit.fill('0')
    await expect(next).toBeDisabled()
    await limit.fill('45')
    await expect(next).toBeEnabled()

    for (const column of ['age', 'sex', 'bmi']) {
      await page.getByRole('button', { name: `Column options for ${column}` }).click()
      await page.getByRole('menuitem', { name: 'Set as group' }).click()
      await expect(page.getByRole('menu')).toHaveCount(0)
    }
    await page.getByRole('button', { name: 'Edit columns' }).click()
    await page.getByRole('checkbox', { name: /show all/i }).uncheck()
    await page.getByRole('switch', { name: 'age' }).check()
    await page.getByRole('switch', { name: 'bmi' }).check()
    await page.getByRole('button', { name: 'Apply' }).click()
    await expect(next).toBeDisabled()
    await expect(page.getByText(/select at least one feature/i)).toBeVisible()
    await page.getByRole('button', { name: 'Column options for bmi' }).click()
    await page.getByRole('menuitem', { name: 'Remove from groups' }).click()
    await next.click()

    await expect(
      page.getByRole('heading', { name: /model evaluation dashboard/i }),
    ).toBeVisible({ timeout: 15000 })

    expect(await workerMocks.getCalls()).toContainEqual(
      expect.objectContaining({
        route: WEBWORKER_ROUTES_ENUM.TABULAR_TRAIN,
        data: {
          task: 'tabular_regression',
          target: 'charges',
          columns: ['age', 'bmi', 'charges', 'sex'],
          preset: 'best',
          time_limit: 45,
          groups: ['age', 'sex'],
          data: {
            age: expect.any(Array),
            sex: expect.any(Array),
            bmi: expect.any(Array),
            charges: expect.any(Array),
          },
        },
      }),
    )
    await page.getByRole('button', { name: 'Predict' }).click()
    const dialog = page.getByRole('dialog')
    await expect(dialog.getByLabel('bmi')).toBeVisible()
    await expect(dialog.getByLabel(/^(age|sex|charges)$/)).toHaveCount(0)
  })
})
