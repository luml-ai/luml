import { useToast } from 'primevue'
import { useAuthStore } from '@/stores/auth'
import { getRateLimitMessage } from '@/helpers/helpers'
import { simpleErrorToast } from '@/lib/primevue/data/toasts'
import type { NavigationGuardNext, RouteLocationNormalized } from 'vue-router'

export async function authMiddleware(
  to: RouteLocationNormalized,
  from: RouteLocationNormalized,
  next: NavigationGuardNext,
) {
  const authStore = useAuthStore()
  if (authStore.isAuth) return next()
  const toast = useToast()
  try {
    await authStore.checkIsLoggedIn()
    const isLoggedIn = authStore.isAuth

    if (to.meta.requireAuth && !isLoggedIn) {
      throw new Error('Login failed')
    } else {
      next()
    }
  } catch (error) {
    const waitMessage = getRateLimitMessage(error)
    if (waitMessage) toast.add(simpleErrorToast(waitMessage))
    if (to.meta.requireAuth) {
      next({ name: 'sign-in', query: { redirect: to.fullPath } })
    } else {
      next()
    }
  }
}
