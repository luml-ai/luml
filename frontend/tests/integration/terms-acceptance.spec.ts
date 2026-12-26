import type { Page, Request } from '@playwright/test'
import { test, expect } from './fixtures/test'
import type { ApiMocks } from './fixtures/api-mocks'
import {
  ORG_ID,
  USER_FIXTURE,
  makeInvitation,
  makeOrbit,
  makeOrganization,
  makeOrganizationDetails,
} from './fixtures/data'

const TERMS = {
  version: '2026-12-06',
  terms_url: 'https://example.com/terms',
  privacy_policy_url: 'https://example.com/privacy',
}
const UNAVAILABLE = { status: 503, body: { detail: 'Service unavailable' } }
const HOME_HEADING = 'The agent-native MLOps platform'
const CHECK_FAILED = 'We could not check whether you have accepted the Terms of Service.'

async function mockOrganizationData(apiMocks: ApiMocks) {
  const organization = makeOrganization()

  await apiMocks.get('**/v1/users/me/organizations', [organization])
  await apiMocks.get('**/v1/users/me/invitations', [makeInvitation({ organization })])
  await apiMocks.get(`**/v1/organizations/${ORG_ID}/orbits`, [makeOrbit()])
  await apiMocks.get(`**/v1/organizations/${ORG_ID}`, makeOrganizationDetails())
}

async function mockUserWhoHasNotAccepted(apiMocks: ApiMocks) {
  const acceptedVersions: unknown[] = []

  await apiMocks.get('**/v1/auth/users/me', () => ({
    ...USER_FIXTURE,
    terms_acceptance_required: acceptedVersions.length === 0,
  }))
  await apiMocks.post('**/v1/auth/terms/accept', (req: Request) => {
    acceptedVersions.push(req.postDataJSON())
    return { detail: 'Terms of Service accepted' }
  })
  await mockOrganizationData(apiMocks)
  return acceptedVersions
}

async function expectNoApplication(page: Page) {
  await expect(page.locator('#header')).toHaveCount(0)
  await expect(page.getByRole('heading', { name: HOME_HEADING })).toHaveCount(0)
  await expect(page.getByRole('dialog')).toHaveCount(1)
}

async function signInWithProfileUnavailable(page: Page, apiMocks: ApiMocks) {
  const profile = { available: false, signedIn: false }

  await apiMocks.get('**/v1/auth/users/me', () => {
    if (!profile.signedIn) return { status: 401, body: { detail: 'Not authenticated' } }
    return profile.available ? USER_FIXTURE : UNAVAILABLE
  })
  await apiMocks.post('**/v1/auth/signin', () => {
    profile.signedIn = true
    return { detail: 'ok', user_id: USER_FIXTURE.id }
  })
  await apiMocks.post('**/v1/auth/logout', () => {
    profile.signedIn = false
    return { detail: 'ok' }
  })
  await mockOrganizationData(apiMocks)

  await page.goto('/sign-in')
  await page.getByLabel('Email').fill('owner@example.com')
  await page.locator('#password input').fill('password123')
  await page.getByRole('button', { name: 'Sign in', exact: true }).click()
  await expect(page.getByText('Service unavailable')).toBeVisible()
  await expect(page).toHaveURL(/\/sign-in$/)
  return profile
}

test.describe('Terms acceptance of a signed-in user', () => {
  test('asks before the invitation dialog of an invitation link opens', async ({
    page,
    apiMocks,
  }) => {
    const acceptedVersions = await mockUserWhoHasNotAccepted(apiMocks)
    await apiMocks.get('**/v1/auth/terms', TERMS)

    await page.goto('/invitations')

    const prompt = page.getByRole('dialog', { name: 'Terms of Service' })
    await expect(prompt.getByRole('link', { name: 'Terms of Service' })).toHaveAttribute(
      'href',
      TERMS.terms_url,
    )
    await expectNoApplication(page)
    await expect(page.getByRole('heading', { name: 'invitation center' })).toHaveCount(0)

    await prompt.getByRole('button', { name: 'Accept and continue' }).click()

    await expect(
      page.getByRole('dialog').getByRole('heading', { name: 'invitation center' }),
    ).toBeVisible()
    await expect(page.getByRole('dialog').getByText('Acme Corp')).toBeVisible()
    await expect(page.getByRole('heading', { name: HOME_HEADING })).toBeVisible()
    await expect(page).toHaveURL(/\/invitations$/)
    expect(acceptedVersions).toEqual([{ version: TERMS.version }])
  })

  test('asks before the API key dialog of an API key link opens', async ({ page, apiMocks }) => {
    const acceptedVersions = await mockUserWhoHasNotAccepted(apiMocks)
    await apiMocks.get('**/v1/auth/terms', TERMS)

    await page.goto('/api-key')

    const prompt = page.getByRole('dialog', { name: 'Terms of Service' })
    await expect(prompt.getByRole('button', { name: 'Accept and continue' })).toBeVisible()
    await expectNoApplication(page)

    await prompt.getByRole('button', { name: 'Accept and continue' }).click()

    await expect(page.getByRole('dialog', { name: 'Api key' })).toBeVisible()
    await expect(page).toHaveURL(/\/api-key$/)
    expect(acceptedVersions).toEqual([{ version: TERMS.version }])
  })

  test('logs out from the prompt without accepting', async ({ page, apiMocks }) => {
    const acceptedVersions = await mockUserWhoHasNotAccepted(apiMocks)
    await apiMocks.get('**/v1/auth/terms', TERMS)
    await apiMocks.post('**/v1/auth/logout', { detail: 'ok' })

    await page.goto('/')
    await page.getByRole('button', { name: 'Log out' }).click()

    await expect(page.getByRole('heading', { name: HOME_HEADING })).toBeVisible()
    await expect(page.getByRole('button', { name: 'Log in' })).toBeVisible()
    await expect(page.getByRole('dialog')).toHaveCount(0)
    expect(acceptedVersions).toEqual([])
  })

  test('logs out from the prompt on an organization page without opening that page', async ({
    page,
    apiMocks,
  }) => {
    let loggedOut = false
    const requestsAfterLogout: string[] = []
    await mockUserWhoHasNotAccepted(apiMocks)
    await apiMocks.get('**/v1/auth/terms', TERMS)
    await apiMocks.post('**/v1/auth/logout', () => {
      loggedOut = true
      return { detail: 'ok' }
    })
    page.on('request', (request) => {
      const { pathname } = new URL(request.url())
      if (loggedOut && pathname.startsWith('/v1/')) {
        requestsAfterLogout.push(`${request.method()} ${pathname}`)
      }
    })

    await page.goto(`/organization/${ORG_ID}`)
    await page
      .getByRole('dialog', { name: 'Terms of Service' })
      .getByRole('button', { name: 'Log out' })
      .click()

    await expect(page.getByRole('heading', { name: HOME_HEADING })).toBeVisible()
    await expect(page.getByRole('button', { name: 'Log in' })).toBeVisible()
    await expect(page).toHaveURL(/\/$/)
    expect(requestsAfterLogout).toEqual([])
  })

  test('offers to retry or log out instead of the application when the Terms cannot be loaded', async ({
    page,
    apiMocks,
  }) => {
    let termsAvailable = false
    await mockUserWhoHasNotAccepted(apiMocks)
    await apiMocks.get('**/v1/auth/terms', () => (termsAvailable ? TERMS : UNAVAILABLE))

    await page.goto('/')

    const dialog = page.getByRole('dialog', { name: 'Terms of Service' })
    await expect(dialog.getByText(CHECK_FAILED)).toBeVisible()
    await expect(dialog.getByRole('button', { name: 'Log out' })).toBeVisible()
    await expectNoApplication(page)

    await dialog.getByRole('button', { name: 'Retry' }).click()
    await expect(dialog.getByText(CHECK_FAILED)).toBeVisible()
    await expectNoApplication(page)

    termsAvailable = true
    await dialog.getByRole('button', { name: 'Retry' }).click()

    await expect(dialog.getByRole('button', { name: 'Accept and continue' })).toBeVisible()
    await expectNoApplication(page)
  })

  test('offers to retry instead of the application when the profile cannot be loaded after sign-in', async ({
    page,
    apiMocks,
  }) => {
    await apiMocks.get('**/v1/auth/terms', TERMS)
    const profile = await signInWithProfileUnavailable(page, apiMocks)

    await page.locator('#header a.logo').click()

    const dialog = page.getByRole('dialog', { name: 'Terms of Service' })
    await expect(dialog.getByText(CHECK_FAILED)).toBeVisible()
    await expect(dialog.getByRole('button', { name: 'Log out' })).toBeVisible()
    await expectNoApplication(page)

    profile.available = true
    await dialog.getByRole('button', { name: 'Retry' }).click()

    await expect(page.getByRole('heading', { name: HOME_HEADING })).toBeVisible()
    await expect(page.getByRole('dialog')).toHaveCount(0)
    await expect(page.locator('#header')).toBeVisible()
    await expect(page.getByRole('button', { name: 'Log in' })).toHaveCount(0)
  })

  test('offers no organization menu on the sign-in page while the profile cannot be loaded', async ({
    page,
    apiMocks,
  }) => {
    await apiMocks.get('**/v1/auth/terms', TERMS)
    await signInWithProfileUnavailable(page, apiMocks)

    await expect(page.locator('#header a.logo')).toBeVisible()
    await expect(page.locator('#header .logo-group')).toHaveCount(0)
  })

  test('logs out when the profile cannot be loaded after sign-in', async ({ page, apiMocks }) => {
    await apiMocks.get('**/v1/auth/terms', TERMS)
    await signInWithProfileUnavailable(page, apiMocks)

    await page.locator('#header a.logo').click()
    await page
      .getByRole('dialog', { name: 'Terms of Service' })
      .getByRole('button', { name: 'Log out' })
      .click()

    await expect(page.getByRole('heading', { name: HOME_HEADING })).toBeVisible()
    await expect(page.getByRole('button', { name: 'Log in' })).toBeVisible()
    await expect(page.getByRole('dialog')).toHaveCount(0)
  })

  test('changes nothing when the Terms are not set up', async ({ page, apiMocks }) => {
    await apiMocks.get('**/v1/auth/terms', { body: 'null' })
    await signInWithProfileUnavailable(page, apiMocks)

    await expect(page.locator('#header .logo-group')).toBeVisible()
    await page.locator('#header a.logo').click()

    await expect(page.getByRole('heading', { name: HOME_HEADING })).toBeVisible()
    await expect(page.getByRole('dialog')).toHaveCount(0)
  })
})
