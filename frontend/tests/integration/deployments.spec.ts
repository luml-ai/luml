import { test, expect } from './fixtures/test'
import type { ApiMocks } from './fixtures/api-mocks'
import {
  ORG_ID,
  ORG_ID_2,
  ORBIT_ID,
  ORBIT_ID_2,
  COLLECTION_ID,
  ARTIFACT_ID,
  DEPLOYMENT_ID,
  DEPLOYMENT_ID_2,
  SATELLITE_ID,
  USER_FIXTURE,
  DeploymentStatus,
  makeOrganization,
  makeOrganizationDetails,
  makeMember,
  makeOrbit,
  makeOrbitDetails,
  makeBucketSecret,
  makeCollection,
  makeArtifact,
  makeDeployment,
} from './fixtures/data'


async function mockDeploymentsBaseline(apiMocks: ApiMocks) {
  await apiMocks.get('**/v1/auth/users/me', USER_FIXTURE)
  await apiMocks.get('**/v1/users/me/organizations', [makeOrganization()])
  await apiMocks.get('**/v1/users/me/invitations', [])

  await apiMocks.get(
    new RegExp(`/v1/organizations/${ORG_ID}/orbits(\\?|$)`),
    [makeOrbit()],
  )
  await apiMocks.get(
    new RegExp(`/v1/organizations/${ORG_ID}(\\?|$)`),
    makeOrganizationDetails({ members: [makeMember()] }),
  )
  await apiMocks.get(
    new RegExp(`/v1/organizations/${ORG_ID}/orbits/${ORBIT_ID}(\\?|$)`),
    makeOrbitDetails({ total_collections: 1, total_artifacts: 1 }),
  )
  await apiMocks.get(
    `**/v1/organizations/${ORG_ID}/bucket-secrets`,
    [makeBucketSecret()],
  )

  await apiMocks.get(
    new RegExp(`/v1/organizations/${ORG_ID}/orbits/${ORBIT_ID}/secrets(\\?|$)`),
    [],
  )

  await apiMocks.get(
    new RegExp(`/v1/organizations/${ORG_ID}/orbits/${ORBIT_ID}/deployments(\\?|$)`),
    [makeDeployment()],
  )

  await apiMocks.get(
    `**/v1/organizations/${ORG_ID}/orbits/${ORBIT_ID}/satellites`,
    [],
  )

  await apiMocks.get(
    `**/v1/organizations/${ORG_ID}/orbits/${ORBIT_ID}/collections/${COLLECTION_ID}/artifacts/${ARTIFACT_ID}`,
    makeArtifact(),
  )
}

const deploymentsUrl = `/organization/${ORG_ID}/orbit/${ORBIT_ID}/deployments`


test.describe('Deployments', () => {
  test.beforeEach(async ({ apiMocks }) => {
    await mockDeploymentsBaseline(apiMocks)
  })


  test.describe('List', () => {
    test('renders deployments table with data', async ({ page }) => {
      await page.goto(deploymentsUrl)

      await expect(
        page.getByRole('heading', { name: 'Deployments', exact: true }),
      ).toBeVisible({ timeout: 15000 })
      await expect(page.getByText('prod-deployment')).toBeVisible({ timeout: 10000 })
    })

    test('shows empty state with "Add new Deployment" card when there are no deployments', async ({
      page,
      apiMocks,
    }) => {
      await apiMocks.get(
        new RegExp(`/v1/organizations/${ORG_ID}/orbits/${ORBIT_ID}/deployments(\\?|$)`),
        [],
      )

      await page.goto(deploymentsUrl)

      await expect(page.getByText('Add new Deployment')).toBeVisible({ timeout: 15000 })
      await expect(
        page.getByText('Instantly deploy models in a single click.'),
      ).toBeVisible()
    })
  })

  test.describe('Search', () => {
    test('filters deployments by global search', async ({ page, apiMocks }) => {
      await apiMocks.get(
        new RegExp(`/v1/organizations/${ORG_ID}/orbits/${ORBIT_ID}/deployments(\\?|$)`),
        [
          makeDeployment(),
          makeDeployment({
            id: DEPLOYMENT_ID_2,
            name: 'staging-deployment',
            tags: ['staging'],
          }),
        ],
      )

      await page.goto(deploymentsUrl)

      await expect(page.getByText('prod-deployment')).toBeVisible({ timeout: 15000 })
      await expect(page.getByText('staging-deployment')).toBeVisible()

      await page.getByPlaceholder('Search').fill('staging')

      await expect(page.getByText('staging-deployment')).toBeVisible()
      await expect(page.getByText('prod-deployment')).not.toBeVisible()
    })
  })


  test.describe('Status tags', () => {
    test('renders different status tags for different deployments', async ({
      page,
      apiMocks,
    }) => {
      await apiMocks.get(
        new RegExp(`/v1/organizations/${ORG_ID}/orbits/${ORBIT_ID}/deployments(\\?|$)`),
        [
          makeDeployment({ id: 'd-active', name: 'active-dep', status: DeploymentStatus.active }),
          makeDeployment({
            id: 'd-pending',
            name: 'pending-dep',
            status: DeploymentStatus.pending,
          }),
          makeDeployment({ id: 'd-failed', name: 'failed-dep', status: DeploymentStatus.failed }),
          makeDeployment({
            id: 'd-shutdown',
            name: 'shutdown-dep',
            status: DeploymentStatus.deletion_pending,
          }),
        ],
      )

      await page.goto(deploymentsUrl)

      await expect(page.getByText('active-dep')).toBeVisible({ timeout: 15000 })
      await expect(page.getByText('Active', { exact: true })).toBeVisible()
      await expect(page.getByText('Pending', { exact: true })).toBeVisible()
      await expect(page.getByText('Failed', { exact: true })).toBeVisible()
      await expect(page.getByText('Shutting down', { exact: true })).toBeVisible()
    })
  })


  test('keeps the deployment draft during exit and clears it before reopening', async ({
    page,
    apiMocks,
  }) => {
    await apiMocks.get('**/collections?*', { items: [], cursor: null })
    await page.goto(deploymentsUrl)
    const create = page.getByRole('button', { name: 'Create deployment' })
    await create.click()
    const dialog = page.getByRole('dialog')
    const name = dialog.getByLabel('Name', { exact: true })
    await name.fill('Draft')
    await page.addStyleTag({
      content: '[role="dialog"][data-state="closed"] { animation-play-state: paused !important }',
    })
    await dialog.getByRole('button', { name: 'Cancel' }).click()
    await expect(dialog).toHaveAttribute('data-state', 'closed')
    await expect(name).toHaveValue('Draft')
    await dialog.evaluate((el) => el.getAnimations().forEach((animation) => animation.finish()))
    await expect(dialog).toHaveCount(0)
    await create.click()
    await expect(name).toHaveValue('')
  })

  test('validates custom variables and submits satellite defaults and monitoring', async ({
    page,
    apiMocks,
  }) => {
    const orbit = `**/v1/organizations/${ORG_ID}/orbits/${ORBIT_ID}`
    await apiMocks.get(`${orbit}/collections?*`, { items: [makeCollection()], cursor: null })
    await apiMocks.get(`${orbit}/artifacts?*`, { items: [makeArtifact()], cursor: null })
    await apiMocks.get(`${orbit}/satellites`, [{
      id: SATELLITE_ID,
      name: 'Available target',
      present_capabilities: ['deploy', 'monitoring'],
      capabilities: {
        deploy: {
          supported_variants: ['tabular'],
          extra_fields_form_spec: [
            { name: 'replicas', type: 'number', default: 2, required: true, validators: [] },
          ],
        },
        monitoring: { features: [] },
      },
    }])
    await apiMocks.post(`${orbit}/deployments`, makeDeployment({
      id: DEPLOYMENT_ID_2,
      name: 'New deployment',
    }))
    await page.goto(deploymentsUrl)
    await page.getByRole('button', { name: 'Create deployment' }).click()
    const dialog = page.getByRole('dialog')
    await dialog.getByLabel('Name', { exact: true }).fill('New deployment')
    for (const [label, option] of [
      ['Collection', 'Main Collection'],
      ['Model', 'model-v1'],
      ['Satellite', 'Available target'],
    ]) {
      await dialog.getByLabel(label, { exact: true }).click()
      await page.getByRole('option', { name: option }).click()
    }
    await dialog.getByRole('switch', { name: 'Live monitoring' }).click()
    await dialog.getByRole('button', { name: 'Add custom variable' }).click()
    const deploy = dialog.getByRole('button', { name: 'Deploy', exact: true })
    await dialog.getByLabel('Custom variable key').fill('LOG_LEVEL')
    await expect(deploy).toBeDisabled()
    await dialog.getByLabel('Custom variable value').fill('debug')
    const request = page.waitForRequest(
      (req) => req.method() === 'POST' && req.url().endsWith('/deployments'),
    )
    await deploy.click()
    expect((await request).postDataJSON()).toMatchObject({
      artifact_id: ARTIFACT_ID,
      satellite_id: SATELLITE_ID,
      monitoring_mode: 'full',
      satellite_parameters: { replicas: 2 },
      env_variables: { LOG_LEVEL: 'debug' },
    })
    await expect(page.getByRole('button', { name: 'Go to Deployments' })).toBeVisible()
  })

  test.describe('Edit deployment', () => {
    test('renames an active deployment via Editor', async ({ page, apiMocks }) => {
      let patchPayload: unknown = null
      await apiMocks.patch(
        `**/v1/organizations/${ORG_ID}/orbits/${ORBIT_ID}/deployments/${DEPLOYMENT_ID}`,
        (req: { postDataJSON: () => unknown }) => {
          patchPayload = req.postDataJSON()
          return makeDeployment({ name: 'renamed-deployment' })
        },
      )

      await page.goto(deploymentsUrl)

      await expect(page.getByText('prod-deployment')).toBeVisible({ timeout: 15000 })
      const row = page.getByRole('row', { name: /prod-deployment/ })
      await row.getByRole('button', { name: 'Deployment settings' }).click()

      const dialog = page
        .getByRole('dialog')
        .filter({ has: page.getByText('deployment settings', { exact: true }) })
      await expect(dialog).toBeVisible()

      await dialog.getByLabel('Name').fill('renamed-deployment')
      await dialog.getByRole('button', { name: 'save changes' }).click()

      await expect.poll(() => patchPayload).toMatchObject({
        name: 'renamed-deployment',
      })
      await expect(
        page.locator('[data-severity="success"]').getByText('Deployment changes saved successfully.'),
      ).toBeVisible()
    })

    test('saves a deployment without a description', async ({ page, apiMocks }) => {
      await apiMocks.get(
        new RegExp(`/v1/organizations/${ORG_ID}/orbits/${ORBIT_ID}/deployments(\\?|$)`),
        [makeDeployment({ description: null })],
      )
      let patchPayload: unknown = null
      await apiMocks.patch(
        `**/v1/organizations/${ORG_ID}/orbits/${ORBIT_ID}/deployments/${DEPLOYMENT_ID}`,
        (req: { postDataJSON: () => unknown }) => {
          patchPayload = req.postDataJSON()
          return makeDeployment({ name: 'renamed-deployment', description: null })
        },
      )

      await page.goto(deploymentsUrl)
      await expect(page.getByText('prod-deployment')).toBeVisible({ timeout: 15000 })
      const row = page.getByRole('row', { name: /prod-deployment/ })
      await row.getByRole('button', { name: 'Deployment settings' }).click()

      const dialog = page
        .getByRole('dialog')
        .filter({ has: page.getByText('deployment settings', { exact: true }) })
      await dialog.getByLabel('Name').fill('renamed-deployment')
      await dialog.getByRole('button', { name: 'save changes' }).click()

      await expect.poll(() => patchPayload).toMatchObject({
        name: 'renamed-deployment',
      })
      expect(patchPayload).not.toHaveProperty('description')
      await expect(
        page.locator('[data-severity="success"]').getByText('Deployment changes saved successfully.'),
      ).toBeVisible()
    })

    for (const name of ['', '   ']) {
      test(`does not save a deployment with the blank name ${JSON.stringify(name)}`, async ({ page, apiMocks }) => {
        let patchCalled = false
        await apiMocks.patch(
          `**/v1/organizations/${ORG_ID}/orbits/${ORBIT_ID}/deployments/${DEPLOYMENT_ID}`,
          () => {
            patchCalled = true
            return makeDeployment({ name })
          },
        )

        await page.goto(deploymentsUrl)
        await expect(page.getByText('prod-deployment')).toBeVisible({ timeout: 15000 })
        const row = page.getByRole('row', { name: /prod-deployment/ })
        await row.getByRole('button', { name: 'Deployment settings' }).click()

        const dialog = page
          .getByRole('dialog')
          .filter({ has: page.getByText('deployment settings', { exact: true }) })
        await expect(dialog.getByRole('button', { name: 'save changes' })).toBeEnabled()
        await dialog.getByLabel('Name').fill(name)
        await dialog.getByRole('button', { name: 'save changes' }).click()

        await expect(dialog).toBeVisible()
        expect(patchCalled).toBe(false)
      })
    }
  })

  test.describe('Soft delete', () => {
    test('stops an active deployment via DeploymentsDelete confirmation', async ({
      page,
      apiMocks,
    }) => {
      let deleteCalled = false
      await apiMocks.delete(
        `**/v1/organizations/${ORG_ID}/orbits/${ORBIT_ID}/deployments/${DEPLOYMENT_ID}`,
        () => {
          deleteCalled = true
          return makeDeployment({ status: DeploymentStatus.deletion_pending })
        },
      )

      await page.goto(deploymentsUrl)
      await expect(page.getByText('prod-deployment')).toBeVisible({ timeout: 15000 })

      const row = page.getByRole('row', { name: /prod-deployment/ })
      await row.getByRole('button', { name: 'Deployment settings' }).click()

      const editor = page
        .getByRole('dialog')
        .filter({ has: page.getByText('deployment settings', { exact: true }) })
      await editor.getByRole('button', { name: /stop deployment/i }).click()

      const stopDialog = page
        .getByRole('dialog')
        .filter({ has: page.getByText('Stop this deployment?', { exact: true }) })
      await expect(stopDialog).toBeVisible()

      await stopDialog.getByLabel('Yes, stop this deployment').check()
      await stopDialog.getByRole('button', { name: 'Stop', exact: true }).click()

      await expect.poll(() => deleteCalled).toBe(true)
      await expect(
        page.locator('[data-severity="success"]').getByText(/is shutting down\./i),
      ).toBeVisible()
    })
  })


  test.describe('Force delete', () => {
    test('force deletes a failed deployment', async ({ page, apiMocks }) => {
      await apiMocks.get(
        new RegExp(`/v1/organizations/${ORG_ID}/orbits/${ORBIT_ID}/deployments(\\?|$)`),
        [makeDeployment({ status: DeploymentStatus.failed })],
      )

      let forceDeleteCalled = false
      await apiMocks.delete(
        `**/v1/organizations/${ORG_ID}/orbits/${ORBIT_ID}/deployments/${DEPLOYMENT_ID}/force`,
        () => {
          forceDeleteCalled = true
          return { detail: 'ok' }
        },
      )

      await page.goto(deploymentsUrl)
      await expect(page.getByText('prod-deployment')).toBeVisible({ timeout: 15000 })

      const row = page.getByRole('row', { name: /prod-deployment/ })
      await row.getByRole('button', { name: 'Deployment settings' }).click()

      const editor = page
        .getByRole('dialog')
        .filter({ has: page.getByText('deployment settings', { exact: true }) })
      await editor.getByRole('button', { name: /force delete deployment/i }).click()

      const forceDialog = page.getByRole('dialog', {
        name: 'Force delete this deployment?',
      })
      await expect(forceDialog).toBeVisible()

      await forceDialog.locator('input').fill('delete')
      await forceDialog.getByRole('button').last().click()

      await expect.poll(() => forceDeleteCalled).toBe(true)
    })
  })

  test.describe('Tabs', () => {
    test('switches to Secrets tab', async ({ page }) => {
      await page.goto(deploymentsUrl)
      await expect(page.getByText('prod-deployment')).toBeVisible({ timeout: 15000 })

      await page.getByRole('tab', { name: 'Secrets' }).click()

      await expect(page.getByRole('button', { name: /Create secret/i })).toBeVisible()
    })
  })


  test.describe('Orbit switch', () => {
    test('switching orbit updates the URL and the deployments list', async ({
      page,
      apiMocks,
    }) => {
      await apiMocks.get(
        new RegExp(`/v1/organizations/${ORG_ID}/orbits(\\?|$)`),
        [
          makeOrbit(),
          makeOrbit({ id: ORBIT_ID_2, name: 'Secondary Orbit' }),
        ],
      )

      await apiMocks.get(
        `**/v1/organizations/${ORG_ID}/orbits/${ORBIT_ID_2}`,
        makeOrbitDetails({
          id: ORBIT_ID_2,
          name: 'Secondary Orbit',
          total_collections: 1,
          total_artifacts: 1,
        }),
      )

      await apiMocks.get(
        new RegExp(`/v1/organizations/${ORG_ID}/orbits/${ORBIT_ID}/deployments(\\?|$)`),
        [makeDeployment()],
      )
      await apiMocks.get(
        new RegExp(`/v1/organizations/${ORG_ID}/orbits/${ORBIT_ID_2}/deployments(\\?|$)`),
        [
          makeDeployment({
            id: DEPLOYMENT_ID_2,
            name: 'orbit-b-deployment',
            orbit_id: ORBIT_ID_2,
          }),
        ],
      )

      await apiMocks.get(
        new RegExp(`/v1/organizations/${ORG_ID}/orbits/${ORBIT_ID_2}/secrets(\\?|$)`),
        [],
      )

      await apiMocks.get(
        new RegExp(`/v1/organizations/${ORG_ID}/orbits/${ORBIT_ID_2}/collections(\\?|$)`),
        { cursor: null, items: [] },
      )

      await page.goto(deploymentsUrl)

      await expect(page.getByText('prod-deployment')).toBeVisible({ timeout: 15000 })

      await page
        .locator('.orbit-popover-wrapper .menu-link')
        .click()

      const popover = page.locator('.orbit-popover-wrapper .list-scroll')
      await popover.getByRole('button', { name: 'Secondary Orbit' }).click()

      await expect(page).toHaveURL(
        new RegExp(`/orbit/${ORBIT_ID_2}/deployments`),
      )
      await expect(page.getByText('orbit-b-deployment')).toBeVisible({ timeout: 10000 })
      await expect(page.getByText('prod-deployment')).not.toBeVisible()

      await page.locator('.orbit-popover-wrapper .menu-link').click()
      await expect(
        page.locator('.orbit-popover-wrapper').getByText('1 collection', { exact: true }),
      ).toBeVisible({ timeout: 5000 })
    })
  })

  test.describe('Organization switch', () => {
    test('switching organization redirects to deployments of the first orbit in the new org', async ({
      page,
      apiMocks,
    }) => {
      await apiMocks.get('**/v1/users/me/organizations', [
        makeOrganization(),
        makeOrganization({ id: ORG_ID_2, name: 'Other Corp' }),
      ])

      await apiMocks.get(
        new RegExp(`/v1/organizations/${ORG_ID_2}/orbits(\\?|$)`),
        [makeOrbit({ id: ORBIT_ID_2, name: 'Org B Orbit' })],
      )
      await apiMocks.get(
        new RegExp(`/v1/organizations/${ORG_ID_2}(\\?|$)`),
        makeOrganizationDetails({ id: ORG_ID_2, name: 'Other Corp', members: [makeMember()] }),
      )
      await apiMocks.get(
        `**/v1/organizations/${ORG_ID_2}/orbits/${ORBIT_ID_2}`,
        makeOrbitDetails({
          id: ORBIT_ID_2,
          name: 'Org B Orbit',
          total_collections: 1,
          total_artifacts: 1,
        }),
      )
      await apiMocks.get(
        `**/v1/organizations/${ORG_ID_2}/bucket-secrets`,
        [],
      )

      await apiMocks.get(
        new RegExp(`/v1/organizations/${ORG_ID_2}/orbits/${ORBIT_ID_2}/deployments(\\?|$)`),
        [
          makeDeployment({
            id: DEPLOYMENT_ID_2,
            name: 'org-b-deployment',
            orbit_id: ORBIT_ID_2,
          }),
        ],
      )
      await apiMocks.get(
        new RegExp(`/v1/organizations/${ORG_ID_2}/orbits/${ORBIT_ID_2}/secrets(\\?|$)`),
        [],
      )

      await apiMocks.get(
        new RegExp(`/v1/organizations/${ORG_ID_2}/orbits/${ORBIT_ID_2}/collections(\\?|$)`),
        { cursor: null, items: [] },
      )

      await page.goto(deploymentsUrl)
      await expect(page.getByText('prod-deployment')).toBeVisible({ timeout: 15000 })

      await page
        .locator('.org-popover-wrapper .menu-link')
        .click()

      const popover = page.locator('.org-popover-wrapper .list-scroll')
      await popover.getByRole('button', { name: 'Other Corp' }).click()

      await expect(page).toHaveURL(
        new RegExp(`/organization/${ORG_ID_2}/orbit/${ORBIT_ID_2}/deployments`),
      )
      await expect(page.getByText('org-b-deployment')).toBeVisible({ timeout: 10000 })
      await expect(page.getByText('prod-deployment')).not.toBeVisible()
    })
  })
})


test.describe('Deployment batch actions', () => {
  test.beforeEach(async ({ apiMocks }) => {
    await mockDeploymentsBaseline(apiMocks)
  })

  test('stops every selected deployment and shows mixed outcomes', async ({ page, apiMocks }) => {
    await apiMocks.get(
      new RegExp(`/v1/organizations/${ORG_ID}/orbits/${ORBIT_ID}/deployments(\\?|$)`),
      [makeDeployment(), makeDeployment({ id: DEPLOYMENT_ID_2, name: 'blocked-deployment' })],
    )
    await apiMocks.post(`**/v1/organizations/${ORG_ID}/orbits/${ORBIT_ID}/deployments/batch`, {
      succeeded: [DEPLOYMENT_ID],
      failed: [{ deployment_id: DEPLOYMENT_ID_2, name: 'blocked-deployment', reason: 'already_pending', message: 'Deployment deletion already pending' }],
    })
    await page.goto(deploymentsUrl)
    await expect(page.getByText('prod-deployment')).toBeVisible()
    await page.getByRole('checkbox', { name:'Select all deployments' }).check()
    await expect(page.getByText('2 Selected')).toBeVisible()
    await page.getByTestId('batch-stop').click()
    const request = page.waitForRequest((req) => req.method() === 'POST' && req.url().endsWith('/deployments/batch'))
    await page.getByRole('alertdialog').getByRole('button', { name: 'Stop', exact: true }).click()
    expect((await request).postDataJSON()).toEqual({ deployment_ids: [DEPLOYMENT_ID, DEPLOYMENT_ID_2], action: 'undeploy' })
    await expect(page.locator('[data-severity="success"]').getByText('Deployment "prod-deployment" is stopping')).toBeVisible()
    await expect(page.getByTestId('batch-results')).toContainText('blocked-deployment')
    await expect(page.getByTestId('batch-results')).toContainText('Deployment deletion already pending')
    await expect(page.getByTestId('batch-results')).not.toContainText('prod-deployment')
  })

  test('force deletes the last deployment and returns to the empty state', async ({ page, apiMocks }) => {
    await apiMocks.get(
      new RegExp(`/v1/organizations/${ORG_ID}/orbits/${ORBIT_ID}/deployments(\\?|$)`),
      [makeDeployment({ status: DeploymentStatus.failed })],
    )
    await apiMocks.post(`**/v1/organizations/${ORG_ID}/orbits/${ORBIT_ID}/deployments/batch`, { succeeded: [DEPLOYMENT_ID], failed: [] })
    await page.goto(deploymentsUrl)
    await expect(page.getByText('prod-deployment')).toBeVisible()
    await page.getByRole('checkbox', { name:'Select all deployments' }).check()
    await page.getByTestId('batch-delete').click()
    await page.getByPlaceholder('delete', { exact: true }).fill('delete')
    await page.getByRole('dialog').getByRole('button', { name: 'force delete', exact: true }).click()
    await expect(page.locator('[data-severity="success"]').getByText('Deployment "prod-deployment" deleted')).toBeVisible()
    await expect(page.getByTestId('batch-results')).toHaveCount(0)
    await expect(page.getByText('Add new Deployment')).toBeVisible()
  })
})
