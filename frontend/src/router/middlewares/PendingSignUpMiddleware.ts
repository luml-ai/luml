import type { NavigationGuardNext, RouteLocationNormalized } from 'vue-router'
import { clearPendingOAuthSignUp } from '@/utils/pendingOAuthSignUp'

export function pendingSignUpMiddleware(
  to: RouteLocationNormalized,
  _from: RouteLocationNormalized,
  next: NavigationGuardNext,
) {
  if (to.name !== 'sign-up-terms') clearPendingOAuthSignUp()
  next()
}
