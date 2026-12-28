import type { IOAuthSignUpPending, TOAuthProvider } from '@/lib/api/api.interfaces'

const STORAGE_KEY = 'pending-oauth-sign-up'

export interface IPendingOAuthSignUp {
  provider: TOAuthProvider
  signup_token: string
  email: string
}

export function storePendingOAuthSignUp(provider: TOAuthProvider, pending: IOAuthSignUpPending) {
  const stored: IPendingOAuthSignUp = {
    provider,
    signup_token: pending.signup_token,
    email: pending.email,
  }
  sessionStorage.setItem(STORAGE_KEY, JSON.stringify(stored))
}

export function getPendingOAuthSignUp(): IPendingOAuthSignUp | null {
  try {
    const stored = JSON.parse(sessionStorage.getItem(STORAGE_KEY) ?? 'null')
    if (
      (stored?.provider === 'google' || stored?.provider === 'microsoft') &&
      typeof stored.signup_token === 'string' &&
      typeof stored.email === 'string'
    ) {
      return stored
    }
  } catch {
    return null
  }
  return null
}

export function clearPendingOAuthSignUp() {
  try {
    sessionStorage.removeItem(STORAGE_KEY)
  } catch {
    return
  }
}
