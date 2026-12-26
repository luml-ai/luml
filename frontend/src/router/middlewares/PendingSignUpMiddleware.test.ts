import type { NavigationGuardNext, RouteLocationNormalized } from 'vue-router'
import { afterEach, beforeEach, describe, expect, it, vi } from 'vitest'
import { getPendingOAuthSignUp, storePendingOAuthSignUp } from '@/utils/pendingOAuthSignUp'
import { pendingSignUpMiddleware } from './PendingSignUpMiddleware'

const PENDING = {
  detail: 'Accept the Terms of Service to create your account',
  signup_token: 'signed.signup.token',
  email: 'new@example.com',
}
const STORED = { provider: 'google', signup_token: PENDING.signup_token, email: PENDING.email }

function navigate(from: string | undefined, to: string) {
  const next = vi.fn() as NavigationGuardNext
  pendingSignUpMiddleware(
    { name: to } as RouteLocationNormalized,
    { name: from } as RouteLocationNormalized,
    next,
  )
  return next
}

describe('pendingSignUpMiddleware', () => {
  beforeEach(() => {
    sessionStorage.clear()
    storePendingOAuthSignUp('google', PENDING)
  })

  afterEach(() => {
    vi.restoreAllMocks()
  })

  it.each(['sign-in', 'sign-up', 'home', 'invitations', '404'])(
    'drops the pending sign-up when the Terms step is left for %s',
    (to) => {
      const next = navigate('sign-up-terms', to)

      expect(getPendingOAuthSignUp()).toBeNull()
      expect(next).toHaveBeenCalledExactlyOnceWith()
    },
  )

  it('drops an abandoned sign-up when the application is opened on another page', () => {
    const next = navigate(undefined, 'home')

    expect(getPendingOAuthSignUp()).toBeNull()
    expect(next).toHaveBeenCalledExactlyOnceWith()
  })

  it('keeps the pending sign-up on the way from the provider callback to the Terms step', () => {
    const next = navigate('sign-in', 'sign-up-terms')

    expect(getPendingOAuthSignUp()).toEqual(STORED)
    expect(next).toHaveBeenCalledExactlyOnceWith()
  })

  it('keeps the pending sign-up when the Terms step is reloaded', () => {
    const next = navigate(undefined, 'sign-up-terms')

    expect(getPendingOAuthSignUp()).toEqual(STORED)
    expect(next).toHaveBeenCalledExactlyOnceWith()
  })

  it('lets the navigation continue when the browser denies the storage', () => {
    vi.spyOn(globalThis, 'sessionStorage', 'get').mockImplementation(() => {
      throw new DOMException('Access is denied for this document.', 'SecurityError')
    })

    const next = navigate(undefined, 'home')

    expect(next).toHaveBeenCalledExactlyOnceWith()
  })
})
