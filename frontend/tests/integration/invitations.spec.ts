import type { Page, Request } from '@playwright/test'
import { test, expect } from './fixtures/test'
import type { ApiMocks } from './fixtures/api-mocks'
import {
  INVITE_ID,
  ORG_ID,
  USER_FIXTURE,
  makeInvitation,
  makeOrbit,
  makeOrganization,
  makeOrganizationDetails,
} from './fixtures/data'

const SIGNIN_SUCCESS = {
  detail: 'ok',
  user_id: USER_FIXTURE.id,
}

const TERMS = {
  version: '2026-12-06',
  terms_url: 'https://example.com/terms',
  privacy_policy_url: 'https://example.com/privacy',
}

const SIGNUP_PENDING = {
  detail: 'Accept the Terms of Service to create your account',
  signup_token: 'signed.signup.token',
  email: 'invitee@example.com',
}

async function startProviderSignUp(
  page: Page,
  apiMocks: ApiMocks,
  provider: string,
  label: string,
) {
  await apiMocks.get('**/v1/auth/terms', TERMS)
  await apiMocks.get(`**/v1/auth/${provider}/callback**`, SIGNUP_PENDING)

  await page.goto('/invitations')
  const appOrigin = new URL(page.url()).origin
  await page.route(`**/v1/auth/${provider}/login`, async (route) => {
    await route.fulfill({
      status: 302,
      headers: {
        location: `${appOrigin}/sign-in?code=oauth-code&state=${provider}.signed.state.token`,
      },
    })
  })
  await page.getByRole('button', { name: `Continue with ${label}` }).click()
  await expect(page).toHaveURL(/\/sign-up\/terms$/)
}

async function mockAuthenticatedInvitationPage(apiMocks: ApiMocks) {
  const organization = makeOrganization()
  const invitation = makeInvitation({ organization })

  await apiMocks.get('**/v1/auth/users/me', USER_FIXTURE)
  await apiMocks.get('**/v1/users/me/organizations', [organization])
  await apiMocks.get('**/v1/users/me/invitations', [invitation])
  await apiMocks.get(`**/v1/organizations/${ORG_ID}/orbits`, [makeOrbit()])
  await apiMocks.get(`**/v1/organizations/${ORG_ID}`, makeOrganizationDetails())
}

test.describe('Invitation links', () => {
  test.beforeEach(async ({ apiMocks }) => {
    await apiMocks.get('**/v1/users/me/invitations/ownership-transfers', [])
  })

  test('redirects unauthenticated users to sign in and preserves the invitation route', async ({
    page,
    apiMocks,
  }) => {
    await apiMocks.get('**/v1/auth/users/me', {
      status: 401,
      body: { detail: 'Not authenticated' },
    })

    await page.goto('/invitations')

    await expect(page).toHaveURL(/\/sign-in\?redirect=\/invitations$/)
  })

  test('returns to invitations after password sign-in', async ({ page, apiMocks }) => {
    let userRequests = 0
    await apiMocks.get('**/v1/auth/users/me', () => {
      userRequests += 1
      return userRequests === 1
        ? { status: 401, body: { detail: 'Not authenticated' } }
        : USER_FIXTURE
    })
    await apiMocks.post('**/v1/auth/signin', SIGNIN_SUCCESS)
    await apiMocks.get('**/v1/users/me/organizations', [makeOrganization()])
    await apiMocks.get('**/v1/users/me/invitations', [])

    await page.goto('/invitations')
    await page.getByLabel('Email').fill('invitee@example.com')
    await page.locator('#password input').fill('password123')
    await page.getByRole('button', { name: 'Sign in', exact: true }).click()

    await expect(page).toHaveURL(/\/invitations$/)
  })

  for (const [provider, label] of [
    ['google', 'Google'],
    ['microsoft', 'Microsoft'],
  ]) {
    test(`returns to invitations after ${label} sign-in`, async ({ page, apiMocks }) => {
      let userRequests = 0
      await apiMocks.get('**/v1/auth/users/me', () => {
        userRequests += 1
        return userRequests === 1
          ? { status: 401, body: { detail: 'Not authenticated' } }
          : USER_FIXTURE
      })
      await apiMocks.get(`**/v1/auth/${provider}/callback**`, SIGNIN_SUCCESS)
      await apiMocks.get('**/v1/users/me/organizations', [makeOrganization()])
      await apiMocks.get('**/v1/users/me/invitations', [])

      await page.goto('/invitations')
      const appOrigin = new URL(page.url()).origin
      const state = `${provider}.signed.state.token`
      await page.route(`**/v1/auth/${provider}/login`, async (route) => {
        await route.fulfill({
          status: 302,
          headers: { location: `${appOrigin}/sign-in?code=oauth-code&state=${state}` },
        })
      })
      const callback = page.waitForRequest(`**/v1/auth/${provider}/callback**`)
      await page.getByRole('button', { name: `Continue with ${label}` }).click()

      const params = new URL((await callback).url()).searchParams
      expect(params.get('code')).toBe('oauth-code')
      expect(params.get('state')).toBe(state)
      await expect(page).toHaveURL(/\/invitations$/)
    })
  }

  for (const [provider, label] of [
    ['google', 'Google'],
    ['microsoft', 'Microsoft'],
  ]) {
    test(`creates a ${label} account only after the Terms are accepted and returns to invitations`, async ({
      page,
      apiMocks,
    }) => {
      let signedUp = false
      const signupBodies: unknown[] = []
      await apiMocks.get('**/v1/auth/users/me', () =>
        signedUp ? USER_FIXTURE : { status: 401, body: { detail: 'Not authenticated' } },
      )
      await apiMocks.post(`**/v1/auth/${provider}/callback/signup`, (req: Request) => {
        signupBodies.push(req.postDataJSON())
        signedUp = true
        return SIGNIN_SUCCESS
      })
      await apiMocks.get('**/v1/users/me/organizations', [makeOrganization()])
      await apiMocks.get('**/v1/users/me/invitations', [])

      await startProviderSignUp(page, apiMocks, provider, label)

      await expect(page.getByRole('heading', { name: 'Create your account' })).toBeVisible()
      await expect(
        page.getByText(/There is no LUML account for invitee@example\.com yet/),
      ).toBeVisible()
      const checkbox = page.getByRole('checkbox', { name: 'I accept the Terms of Service' })
      await expect(checkbox).not.toBeChecked()

      await page.getByRole('button', { name: 'Create account' }).click()
      await expect(page.getByText('Accept the Terms of Service to continue.')).toBeVisible()
      expect(signupBodies).toEqual([])

      await checkbox.check()
      await page.getByRole('button', { name: 'Create account' }).click()

      await expect(page).toHaveURL(/\/invitations$/)
      expect(signupBodies).toEqual([
        { signup_token: SIGNUP_PENDING.signup_token, terms_version: TERMS.version },
      ])
    })
  }

  test('opens the invitation route with a retry when the profile of the new account cannot be loaded', async ({
    page,
    apiMocks,
  }) => {
    const account = { created: false, profileAvailable: false }
    const signupBodies: unknown[] = []
    await apiMocks.get('**/v1/auth/users/me', () => {
      if (!account.created) return { status: 401, body: { detail: 'Not authenticated' } }
      return account.profileAvailable
        ? USER_FIXTURE
        : { status: 503, body: { detail: 'Service unavailable' } }
    })
    await apiMocks.post('**/v1/auth/google/callback/signup', (req: Request) => {
      signupBodies.push(req.postDataJSON())
      account.created = true
      return SIGNIN_SUCCESS
    })
    await apiMocks.get('**/v1/users/me/organizations', [makeOrganization()])
    await apiMocks.get('**/v1/users/me/invitations', [])

    await startProviderSignUp(page, apiMocks, 'google', 'Google')
    await page.getByRole('checkbox', { name: 'I accept the Terms of Service' }).check()
    await page.getByRole('button', { name: 'Create account' }).click()

    await expect(page).toHaveURL(/\/invitations$/)
    const dialog = page.getByRole('dialog', { name: 'Terms of Service' })
    await expect(dialog.getByRole('button', { name: 'Log out' })).toBeVisible()
    await expect(page.getByRole('button', { name: 'Create account' })).toHaveCount(0)

    account.profileAvailable = true
    await dialog.getByRole('button', { name: 'Retry' }).click()

    await expect(page.getByRole('heading', { name: 'invitation center' })).toBeVisible()
    await expect(page).toHaveURL(/\/invitations$/)
    expect(signupBodies).toEqual([
      { signup_token: SIGNUP_PENDING.signup_token, terms_version: TERMS.version },
    ])
  })

  test('returns to sign in with the invitation route kept when the Terms step is cancelled', async ({
    page,
    apiMocks,
  }) => {
    let signupCalled = false
    await apiMocks.get('**/v1/auth/users/me', {
      status: 401,
      body: { detail: 'Not authenticated' },
    })
    await apiMocks.post('**/v1/auth/google/callback/signup', () => {
      signupCalled = true
      return SIGNIN_SUCCESS
    })

    await startProviderSignUp(page, apiMocks, 'google', 'Google')
    await page.getByRole('button', { name: 'Cancel' }).click()

    await expect(page).toHaveURL(/\/sign-in\?redirect=\/invitations$/)
    expect(signupCalled).toBe(false)

    await page.goto('/sign-up/terms')
    await expect(page).toHaveURL(/\/sign-in$/)
  })

  test('keeps the Terms step when the page is reloaded', async ({ page, apiMocks }) => {
    await apiMocks.get('**/v1/auth/users/me', {
      status: 401,
      body: { detail: 'Not authenticated' },
    })

    await startProviderSignUp(page, apiMocks, 'google', 'Google')
    await page.reload()

    await expect(page).toHaveURL(/\/sign-up\/terms$/)
    await expect(
      page.getByText(/There is no LUML account for invitee@example\.com yet/),
    ).toBeVisible()
    await expect(
      page.getByRole('checkbox', { name: 'I accept the Terms of Service' }),
    ).not.toBeChecked()
  })

  test('drops the pending sign-up when the Terms step is left without cancelling', async ({
    page,
    apiMocks,
  }) => {
    await apiMocks.get('**/v1/auth/users/me', {
      status: 401,
      body: { detail: 'Not authenticated' },
    })

    await startProviderSignUp(page, apiMocks, 'google', 'Google')
    await page.goBack()
    await expect(page).toHaveURL(/\/sign-in\?redirect=/)

    await page.goto('/sign-up/terms')
    await expect(page).toHaveURL(/\/sign-in$/)
  })

  test('shows the reason and stays on the Terms step when the sign-up session has expired', async ({
    page,
    apiMocks,
  }) => {
    await apiMocks.get('**/v1/auth/users/me', {
      status: 401,
      body: { detail: 'Not authenticated' },
    })
    await apiMocks.post('**/v1/auth/google/callback/signup', {
      status: 400,
      body: {
        detail: 'The sign-up session is invalid or has expired. Sign in again to start over.',
      },
    })

    await startProviderSignUp(page, apiMocks, 'google', 'Google')
    await page.getByRole('checkbox', { name: 'I accept the Terms of Service' }).check()
    await page.getByRole('button', { name: 'Create account' }).click()

    await expect(
      page.getByText('The sign-up session is invalid or has expired. Sign in again to start over.'),
    ).toBeVisible()
    await expect(page).toHaveURL(/\/sign-up\/terms$/)
  })

  test('preserves invitations through registration and email confirmation', async ({
    page,
    apiMocks,
  }) => {
    let userRequests = 0
    await apiMocks.get('**/v1/auth/users/me', () => {
      userRequests += 1
      return userRequests === 1
        ? { status: 401, body: { detail: 'Not authenticated' } }
        : USER_FIXTURE
    })
    await apiMocks.post('**/v1/auth/signup', { detail: 'Please confirm your email address' })
    await apiMocks.post('**/v1/auth/signin', SIGNIN_SUCCESS)
    await apiMocks.get('**/v1/users/me/organizations', [makeOrganization()])
    await apiMocks.get('**/v1/users/me/invitations', [])

    await page.goto('/invitations')
    await page.getByRole('link', { name: 'Sign up' }).click()
    await expect(page).toHaveURL(/\/sign-up\?redirect=\/invitations$/)

    await page.getByLabel('Name').fill('Invitee')
    await page.getByLabel('Email').fill('invitee@example.com')
    await page.locator('#password input').fill('password123')
    await page.getByRole('button', { name: 'Sign up', exact: true }).click()
    await expect(page).toHaveURL(/\/email-check\?redirect=\/invitations$/)

    await page.goto('/email-confirmed')
    await page.getByRole('button', { name: 'Go to account' }).click()
    await expect(page).toHaveURL(/\/sign-in\?redirect=\/invitations$/)

    await page.getByLabel('Email').fill('invitee@example.com')
    await page.locator('#password input').fill('password123')
    await page.getByRole('button', { name: 'Sign in', exact: true }).click()
    await expect(page).toHaveURL(/\/invitations$/)
  })

  test('opens the invitation dialog over the home page for authenticated users', async ({
    page,
    apiMocks,
  }) => {
    await mockAuthenticatedInvitationPage(apiMocks)

    await page.goto('/invitations')

    await expect(page).toHaveURL(/\/invitations$/)
    await expect(
      page.getByRole('heading', { name: 'The agent-native MLOps platform' }),
    ).toBeVisible()
    await expect(
      page.getByRole('dialog').getByRole('heading', { name: 'invitation center' }),
    ).toBeVisible()
    await expect(page.getByRole('dialog').getByText('Acme Corp')).toBeVisible()
  })

  test('tells below the list that the organization agreement covers the work', async ({
    page,
    apiMocks,
  }) => {
    await mockAuthenticatedInvitationPage(apiMocks)
    await apiMocks.get('**/v1/auth/terms', TERMS)

    await page.goto('/invitations')

    const dialog = page.getByRole('dialog')
    await expect(dialog.getByText('Acme Corp')).toBeVisible()
    await expect(
      dialog.getByText('Work in an organization you join is covered by its agreement with LUML.'),
    ).toBeVisible()
    await expect(dialog.getByRole('link', { name: 'agreement with LUML' })).toHaveAttribute(
      'href',
      TERMS.terms_url,
    )
    await expect(dialog.getByRole('checkbox')).toHaveCount(0)
  })

  test('returns to the home route when the invitation dialog is closed', async ({
    page,
    apiMocks,
  }) => {
    await mockAuthenticatedInvitationPage(apiMocks)

    await page.goto('/invitations')
    await page.getByRole('dialog').getByRole('button', { name: 'Close' }).click()

    await expect(page.getByRole('dialog')).toBeHidden()
    await expect(page).toHaveURL(/\/$/)
  })

  test('opens the invitation dialog from the bell button', async ({ page, apiMocks }) => {
    await mockAuthenticatedInvitationPage(apiMocks)

    await page.goto('/')
    await page.getByRole('button', { name: 'Invitations' }).click()

    await expect(page.getByRole('dialog').getByText('Acme Corp')).toBeVisible()
    await expect(page).toHaveURL(/\/$/)
  })

  test('shows loading while invitations are being fetched', async ({ page, apiMocks }) => {
    let resolveInvitations: (value: unknown[]) => void = () => {}
    const invitations = new Promise<unknown[]>((resolve) => {
      resolveInvitations = resolve
    })

    await apiMocks.get('**/v1/auth/users/me', USER_FIXTURE)
    await apiMocks.get('**/v1/users/me/organizations', [makeOrganization()])
    await apiMocks.get('**/v1/users/me/invitations', () => invitations)

    await page.goto('/invitations')
    await expect(page.getByText('Loading invitations...')).toBeVisible()

    resolveInvitations([])
    await expect(
      page.getByText('There are currently no invitations awaiting response.'),
    ).toBeVisible()
  })

  test('shows an error and retries loading invitations', async ({ page, apiMocks }) => {
    let invitationRequests = 0
    await apiMocks.get('**/v1/auth/users/me', USER_FIXTURE)
    await apiMocks.get('**/v1/users/me/organizations', [makeOrganization()])
    await apiMocks.get('**/v1/users/me/invitations', () => {
      invitationRequests += 1
      return invitationRequests === 1
        ? { status: 500, body: { detail: 'Unavailable' } }
        : [makeInvitation({ organization: makeOrganization() })]
    })

    await page.goto('/invitations')
    await expect(page.getByText('Failed to load invitations.')).toBeVisible()
    await page.getByRole('button', { name: 'Retry' }).click()

    await expect(page.getByRole('dialog').getByText('Acme Corp')).toBeVisible()
  })

  test('accepts an invitation and shows success', async ({ page, apiMocks }) => {
    await mockAuthenticatedInvitationPage(apiMocks)
    await apiMocks.post(`**/v1/users/me/invitations/${INVITE_ID}/accept`, {})

    await page.goto('/invitations')
    await page.getByRole('button', { name: 'Accept invitation' }).click()

    await expect(page.getByText('You’ve joined the organization successfully.')).toBeVisible()
    await expect(
      page.getByText('There are currently no invitations awaiting response.'),
    ).toBeVisible()
  })

  test('keeps an invitation when accepting fails', async ({ page, apiMocks }) => {
    await mockAuthenticatedInvitationPage(apiMocks)
    await apiMocks.post(`**/v1/users/me/invitations/${INVITE_ID}/accept`, {
      status: 500,
      body: { detail: 'Unavailable' },
    })

    await page.goto('/invitations')
    await page.getByRole('button', { name: 'Accept invitation' }).click()

    await expect(page.getByText('Failed to accept the invitation')).toBeVisible()
    await expect(page.getByRole('dialog').getByText('Acme Corp')).toBeVisible()
  })

  test('declines an invitation and shows success', async ({ page, apiMocks }) => {
    await mockAuthenticatedInvitationPage(apiMocks)
    await apiMocks.post(`**/v1/users/me/invitations/${INVITE_ID}/reject`, {})

    await page.goto('/invitations')
    await page.getByRole('button', { name: 'Decline invitation' }).click()

    await expect(page.getByText('The invitation has been declined.')).toBeVisible()
    await expect(
      page.getByText('There are currently no invitations awaiting response.'),
    ).toBeVisible()
  })

  test('keeps an invitation when declining fails', async ({ page, apiMocks }) => {
    await mockAuthenticatedInvitationPage(apiMocks)
    await apiMocks.post(`**/v1/users/me/invitations/${INVITE_ID}/reject`, {
      status: 500,
      body: { detail: 'Unavailable' },
    })

    await page.goto('/invitations')
    await page.getByRole('button', { name: 'Decline invitation' }).click()

    await expect(page.getByText('Failed to reject the invitation')).toBeVisible()
    await expect(page.getByRole('dialog').getByText('Acme Corp')).toBeVisible()
  })
})
