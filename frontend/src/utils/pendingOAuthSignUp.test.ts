import { beforeEach, describe, expect, it } from 'vitest'
import {
  clearPendingOAuthSignUp,
  getPendingOAuthSignUp,
  storePendingOAuthSignUp,
} from './pendingOAuthSignUp'

const STORAGE_KEY = 'pending-oauth-sign-up'
const PENDING = {
  detail: 'Accept the Terms of Service to create your account',
  signup_token: 'signed.signup.token',
  email: 'new@example.com',
}

describe('pending OAuth sign-up', () => {
  beforeEach(() => {
    sessionStorage.clear()
    localStorage.clear()
  })

  it('keeps the provider, the token and the email for the current tab only', () => {
    storePendingOAuthSignUp('microsoft', PENDING)

    expect(getPendingOAuthSignUp()).toEqual({
      provider: 'microsoft',
      signup_token: PENDING.signup_token,
      email: PENDING.email,
    })
    expect(localStorage.length).toBe(0)
  })

  it('has nothing to return before a sign-up starts and after it is cleared', () => {
    expect(getPendingOAuthSignUp()).toBeNull()

    storePendingOAuthSignUp('google', PENDING)
    clearPendingOAuthSignUp()

    expect(getPendingOAuthSignUp()).toBeNull()
  })

  it.each([
    ['text that is not JSON', 'not json'],
    ['an unknown provider', JSON.stringify({ ...PENDING, provider: 'github' })],
    ['a missing token', JSON.stringify({ provider: 'google', email: PENDING.email })],
    ['a missing email', JSON.stringify({ provider: 'google', signup_token: 'token' })],
  ])('ignores %s in the storage', (_, stored) => {
    sessionStorage.setItem(STORAGE_KEY, stored)

    expect(getPendingOAuthSignUp()).toBeNull()
  })
})
