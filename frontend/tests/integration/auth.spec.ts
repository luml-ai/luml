import type { Page } from '@playwright/test'
import { test, expect } from './fixtures/test'

const USER_FIXTURE = {
  id: '3fa85f64-5717-4562-b3fc-2c963f66afa6',
  email: 'test@example.com',
  full_name: 'Test User',
  disabled: false,
  photo: '',
  has_api_key: false,
}

const SIGNIN_SUCCESS = {
  detail: 'ok',
  user_id: USER_FIXTURE.id,
}

const TERMS = {
  version: '2026-12-06',
  terms_url: 'https://example.com/terms',
  privacy_policy_url: 'https://example.com/privacy',
}

async function fillSignUpForm(page: Page) {
  await page.getByLabel('Name').fill('New User')
  await page.getByLabel('Email').fill('new@example.com')
  await page.locator('#password input').fill('password123')
}

test.describe('Auth — Sign in', () => {
  test.beforeEach(async ({ apiMocks }) => {
    await apiMocks.get('**/v1/auth/users/me', {
      status: 401,
      body: { detail: 'Not authenticated' },
    })
  })


  test.describe('Render', () => {
    test('renders sign-in form with all required elements', async ({ page }) => {
      await page.goto('/sign-in')

      await expect(page.getByRole('heading', { name: 'Sign in' })).toBeVisible()
      await expect(page.getByText('Welcome to LUML')).toBeVisible()

      await expect(page.getByLabel('Email')).toBeVisible()
      await expect(page.locator('#password input')).toBeVisible()
      await expect(page.getByRole('button', { name: 'Sign in', exact: true })).toBeVisible()

      await expect(page.getByRole('link', { name: 'Sign up' })).toBeVisible()
      await expect(page.getByRole('link', { name: 'Forgot password?' })).toBeVisible()

      await expect(page.getByRole('button', { name: /Continue with Google/i })).toBeVisible()
      await expect(page.getByRole('button', { name: /Continue with Microsoft/i })).toBeVisible()
    })
  })


  test.describe('Successful login', () => {
    test('signs in with valid credentials and redirects to home', async ({ page, apiMocks }) => {
      await apiMocks.post('**/v1/auth/signin', SIGNIN_SUCCESS)
      await apiMocks.get('**/v1/auth/users/me', USER_FIXTURE)

      await page.goto('/sign-in')
      await page.getByLabel('Email').fill('test@example.com')
      await page.locator('#password input').fill('password123')

      const signinRequest = page.waitForRequest(
        (req) => req.url().includes('/v1/auth/signin') && req.method() === 'POST',
      )
      await page.getByRole('button', { name: 'Sign in', exact: true }).click()
      await signinRequest

      await expect(page).toHaveURL(/\/$/)
    })

    test('signs in and respects ?redirect= query param', async ({ page, apiMocks }) => {
      await apiMocks.post('**/v1/auth/signin', SIGNIN_SUCCESS)
      await apiMocks.get('**/v1/auth/users/me', USER_FIXTURE)

      await page.goto('/sign-in?redirect=/regression')
      await page.getByLabel('Email').fill('test@example.com')
      await page.locator('#password input').fill('password123')
      await page.getByRole('button', { name: 'Sign in', exact: true }).click()

      await expect(page).toHaveURL(/\/regression$/)
    })

    test('sends correct payload to /v1/auth/signin', async ({ page, apiMocks }) => {
      await apiMocks.post('**/v1/auth/signin', SIGNIN_SUCCESS)
      await apiMocks.get('**/v1/auth/users/me', USER_FIXTURE)

      await page.goto('/sign-in')
      await page.getByLabel('Email').fill('test@example.com')
      await page.locator('#password input').fill('password123')

      const requestPromise = page.waitForRequest(
        (req) => req.url().includes('/v1/auth/signin') && req.method() === 'POST',
      )
      await page.getByRole('button', { name: 'Sign in', exact: true }).click()
      const request = await requestPromise

      expect(request.postDataJSON()).toEqual({
        email: 'test@example.com',
        password: 'password123',
      })
    })
  })

  test.describe('Failed login', () => {
    test('shows backend error message on wrong credentials (401, string detail)', async ({
      page,
      apiMocks,
    }) => {
      await apiMocks.post('**/v1/auth/signin', {
        status: 401,
        body: { detail: 'Invalid credentials' },
      })

      await page.goto('/sign-in')
      await page.getByLabel('Email').fill('test@example.com')
      await page.locator('#password input').fill('wrongpassword')
      await page.getByRole('button', { name: 'Sign in', exact: true }).click()

      await expect(page.getByText('Invalid credentials')).toBeVisible()
      await expect(page).toHaveURL(/\/sign-in/)
    })

    test('shows first validation msg when backend returns 422 (array detail)', async ({
      page,
      apiMocks,
    }) => {
      await apiMocks.post('**/v1/auth/signin', {
        status: 422,
        body: {
          detail: [
            { loc: ['body', 'email'], msg: 'Email is not registered', type: 'value_error' },
          ],
        },
      })

      await page.goto('/sign-in')
      await page.getByLabel('Email').fill('unknown@example.com')
      await page.locator('#password input').fill('password123')
      await page.getByRole('button', { name: 'Sign in', exact: true }).click()

      await expect(page.getByText('Email is not registered')).toBeVisible()
    })

    test('shows fallback "Form is invalid" on unexpected error shape', async ({
      page,
      apiMocks,
    }) => {
      await apiMocks.post('**/v1/auth/signin', {
        status: 500,
        body: {},
      })

      await page.goto('/sign-in')
      await page.getByLabel('Email').fill('test@example.com')
      await page.locator('#password input').fill('password123')
      await page.getByRole('button', { name: 'Sign in', exact: true }).click()

      await expect(page.getByText('Request failed with status code 500')).toBeVisible()
    })

    test('clears error message when user edits any input', async ({ page, apiMocks }) => {
      await apiMocks.post('**/v1/auth/signin', {
        status: 401,
        body: { detail: 'Invalid credentials' },
      })

      await page.goto('/sign-in')
      await page.getByLabel('Email').fill('test@example.com')
      await page.locator('#password input').fill('wrongpassword')
      await page.getByRole('button', { name: 'Sign in', exact: true }).click()
      await expect(page.getByText('Invalid credentials')).toBeVisible()
      await page.locator('#password input').fill('newpassword123')
      await expect(page.getByText('Invalid credentials')).toBeHidden()
    })
  })


  test.describe('Validation', () => {
    test('shows email + password errors when submitting empty form', async ({ page, apiMocks }) => {
      let signinCalled = false
      await apiMocks.post('**/v1/auth/signin', () => {
        signinCalled = true
        return SIGNIN_SUCCESS
      })

      await page.goto('/sign-in')
      await page.getByRole('button', { name: 'Sign in', exact: true }).click()

      await expect(page.getByText('Email is incorrect')).toBeVisible()
      await expect(page.getByText('Password must be between 8 and 128 characters')).toBeVisible()
      expect(signinCalled).toBe(false)
    })

    test('shows email error on blur when email is invalid', async ({ page }) => {
      await page.goto('/sign-in')
      await page.getByLabel('Email').fill('not-an-email')
      await page.locator('#password input').click()
      await expect(page.getByText('Email is incorrect')).toBeVisible()
    })

    test('shows password error on blur when password is too short', async ({ page }) => {
      await page.goto('/sign-in')
      await page.locator('#password input').fill('short')
      await page.getByLabel('Email').click()
      await expect(page.getByText('Password must be between 8 and 128 characters')).toBeVisible()
    })

    test('does not call signin API when validation fails on submit', async ({
      page,
      apiMocks,
    }) => {
      let signinCalled = false
      await apiMocks.post('**/v1/auth/signin', () => {
        signinCalled = true
        return SIGNIN_SUCCESS
      })

      await page.goto('/sign-in')
      await page.getByLabel('Email').fill('not-an-email')
      await page.locator('#password input').fill('short')
      await page.getByRole('button', { name: 'Sign in', exact: true }).click()

      await expect(page.getByText('Email is incorrect')).toBeVisible()
      expect(signinCalled).toBe(false)
    })
  })


  test.describe('Navigation', () => {
    test('navigates to sign-up page', async ({ page }) => {
      await page.goto('/sign-in')
      await page.getByRole('link', { name: 'Sign up' }).click()
      await expect(page).toHaveURL(/\/sign-up$/)
    })

    test('navigates to forgot-password page', async ({ page }) => {
      await page.goto('/sign-in')
      await page.getByRole('link', { name: 'Forgot password?' }).click()
      await expect(page).toHaveURL(/\/forgot-password$/)
    })
  })
})

test.describe('Auth — Sign up', () => {
  test.beforeEach(async ({ apiMocks }) => {
    await apiMocks.get('**/v1/auth/users/me', {
      status: 401,
      body: { detail: 'Not authenticated' },
    })
    await apiMocks.get('**/v1/auth/terms', TERMS)
  })

  test('asks to accept the Terms with an unticked checkbox and links the Privacy Policy', async ({
    page,
  }) => {
    await page.goto('/sign-up')

    await expect(
      page.getByRole('checkbox', { name: 'I accept the Terms of Service' }),
    ).not.toBeChecked()
    await expect(page.getByRole('checkbox')).toHaveCount(1)
    await expect(page.getByRole('link', { name: 'Terms of Service' })).toHaveAttribute(
      'href',
      TERMS.terms_url,
    )
    await expect(page.getByRole('link', { name: 'Privacy Policy' })).toHaveAttribute(
      'href',
      TERMS.privacy_policy_url,
    )
    await expect(page.getByText(/you agree/i)).toHaveCount(0)
  })

  test('does not sign up until the Terms are accepted', async ({ page, apiMocks }) => {
    let signupCalled = false
    await apiMocks.post('**/v1/auth/signup', () => {
      signupCalled = true
      return { detail: 'Please confirm your email address' }
    })

    await page.goto('/sign-up')
    await fillSignUpForm(page)
    await page.getByRole('button', { name: 'Sign up', exact: true }).click()

    await expect(page.getByText('Accept the Terms of Service to continue.')).toBeVisible()
    await expect(page).toHaveURL(/\/sign-up$/)
    expect(signupCalled).toBe(false)
  })

  test('sends the accepted Terms version with the sign-up', async ({ page, apiMocks }) => {
    await apiMocks.post('**/v1/auth/signup', { detail: 'Please confirm your email address' })

    await page.goto('/sign-up')
    await fillSignUpForm(page)
    await page.getByRole('checkbox', { name: 'I accept the Terms of Service' }).check()

    const requestPromise = page.waitForRequest(
      (req) => req.url().includes('/v1/auth/signup') && req.method() === 'POST',
    )
    await page.getByRole('button', { name: 'Sign up', exact: true }).click()
    const request = await requestPromise

    expect(request.postDataJSON()).toEqual({
      email: 'new@example.com',
      password: 'password123',
      full_name: 'New User',
      terms_version: TERMS.version,
    })
    await expect(page).toHaveURL(/\/email-check$/)
  })

  test('keeps the sign-up page when the Terms have changed in the meantime', async ({
    page,
    apiMocks,
  }) => {
    const NEWER_TERMS = { ...TERMS, version: '2027-01-15' }
    let termsRequests = 0
    await apiMocks.get('**/v1/auth/terms', () => {
      termsRequests += 1
      return termsRequests === 1 ? TERMS : NEWER_TERMS
    })
    await apiMocks.post('**/v1/auth/signup', {
      status: 409,
      body: {
        detail: 'The Terms of Service have changed. Read the current version and accept again.',
      },
    })

    await page.goto('/sign-up')
    await fillSignUpForm(page)
    const checkbox = page.getByRole('checkbox', { name: 'I accept the Terms of Service' })
    await checkbox.check()
    await page.getByRole('button', { name: 'Sign up', exact: true }).click()

    await expect(
      page.getByText(
        'The Terms of Service have changed. Read the current version and accept again.',
      ),
    ).toBeVisible()
    await expect(checkbox).not.toBeChecked()
    await expect(page).toHaveURL(/\/sign-up$/)
  })
})
