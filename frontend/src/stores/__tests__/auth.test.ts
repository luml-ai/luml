import { createPinia, setActivePinia } from 'pinia'
import type { NavigationGuardNext, RouteLocationNormalized } from 'vue-router'
import { beforeEach, describe, expect, it, vi } from 'vitest'

const apiMocks = vi.hoisted(() => ({
  signIn: vi.fn(),
  googleLogin: vi.fn(),
  microsoftLogin: vi.fn(),
  oauthSignUp: vi.fn(),
  logout: vi.fn(),
}))
const userStore = vi.hoisted(() => ({
  loadUser: vi.fn(),
  resetUser: vi.fn(),
  getUserEmail: 'user@example.com',
}))

vi.mock('@/lib/api', () => ({ api: apiMocks }))
vi.mock('@/stores/user', () => ({ useUserStore: () => userStore }))
vi.mock('@/lib/analytics/AnalyticsService', () => ({
  AnalyticsService: { identify: vi.fn() },
}))
vi.mock('vue-router', () => ({
  useRoute: () => ({ meta: {} }),
  useRouter: () => ({ push: vi.fn() }),
}))

import { useAuthStore } from '../auth'
import { authMiddleware } from '@/router/middlewares/AuthMiddleware'
import { getPendingOAuthSignUp, storePendingOAuthSignUp } from '@/utils/pendingOAuthSignUp'

const from = {} as RouteLocationNormalized

const navigate = async (fullPath: string, meta = {}) => {
  const next = vi.fn() as NavigationGuardNext
  await authMiddleware({ fullPath, meta } as RouteLocationNormalized, from, next)
  return next
}

describe('authentication session check', () => {
  beforeEach(() => {
    setActivePinia(createPinia())
    vi.resetAllMocks()
    userStore.loadUser.mockRejectedValue(new Error('Unauthorized'))
  })

  it('checks anonymous users once while navigating public pages', async () => {
    for (const path of ['/', '/sign-in', '/sign-up', '/setup']) {
      const next = await navigate(path)
      expect(next).toHaveBeenCalledOnce()
      expect(next).toHaveBeenCalledWith()
    }

    expect(useAuthStore().isAuth).toBe(false)
    expect(userStore.loadUser).toHaveBeenCalledOnce()
  })

  it('restores an existing session on a public entry page', async () => {
    userStore.loadUser.mockResolvedValue(undefined)

    const next = await navigate('/setup')

    expect(next).toHaveBeenCalledWith()
    expect(useAuthStore().isAuth).toBe(true)
    expect(userStore.loadUser).toHaveBeenCalledOnce()
  })

  it('shares the initial session check between concurrent navigations', async () => {
    let rejectCheck = (_error: Error) => {}
    userStore.loadUser.mockReturnValue(
      new Promise<void>((_resolve, reject) => {
        rejectCheck = reject
      }),
    )

    const publicNavigation = navigate('/')
    const protectedNavigation = navigate('/invitations', {
      requireAuth: true,
    })
    expect(userStore.loadUser).toHaveBeenCalledOnce()

    rejectCheck(new Error('Unauthorized'))
    const [publicNext, protectedNext] = await Promise.all([publicNavigation, protectedNavigation])
    expect(publicNext).toHaveBeenCalledWith()
    expect(protectedNext).toHaveBeenCalledWith({
      name: 'sign-in',
      query: { redirect: '/invitations' },
    })
  })

  it('keeps protected routes guarded after an anonymous session check', async () => {
    await navigate('/')

    const next = await navigate('/dashboard', { requireAuth: true })
    const invitationNext = await navigate('/invitations', {
      requireAuth: true,
    })

    expect(next).toHaveBeenCalledWith({
      name: 'sign-in',
      query: { redirect: '/dashboard' },
    })
    expect(invitationNext).toHaveBeenCalledWith({
      name: 'sign-in',
      query: { redirect: '/invitations' },
    })
    expect(userStore.loadUser).toHaveBeenCalledOnce()
  })

  it('does not repeat a failed session check on navigation', async () => {
    userStore.loadUser.mockRejectedValue(new Error('Network unavailable'))

    await navigate('/')
    const next = await navigate('/sign-in')

    expect(next).toHaveBeenCalledWith()
    expect(useAuthStore().isAuth).toBe(false)
    expect(userStore.loadUser).toHaveBeenCalledOnce()
  })

  it.each([
    { provider: 'Google', request: apiMocks.googleLogin },
    { provider: 'Microsoft', request: apiMocks.microsoftLogin },
  ])(
    'hands back a pending $provider sign-up without opening a session',
    async ({ provider, request }) => {
      const pending = { detail: 'Accept', signup_token: 'pending', email: 'new@example.com' }
      request.mockResolvedValue(pending)
      const store = useAuthStore()

      const result =
        provider === 'Google'
          ? await store.loginWithGoogle('code', 'state')
          : await store.loginWithMicrosoft('code', 'state')

      expect(request).toHaveBeenCalledExactlyOnceWith({ code: 'code', state: 'state' })
      expect(result).toEqual(pending)
      expect(store.isAuth).toBe(false)
      expect(userStore.loadUser).not.toHaveBeenCalled()
    },
  )

  it.each(['google', 'microsoft'] as const)(
    'opens a session once a pending %s sign-up is completed',
    async (provider) => {
      userStore.loadUser.mockResolvedValue(undefined)
      apiMocks.oauthSignUp.mockResolvedValue({ user_id: 1 })
      const store = useAuthStore()

      await store.completeOAuthSignUp(provider, 'pending', '2026-12-06')

      expect(apiMocks.oauthSignUp).toHaveBeenCalledExactlyOnceWith(provider, {
        signup_token: 'pending',
        terms_version: '2026-12-06',
      })
      expect(store.isAuth).toBe(true)
      expect(userStore.loadUser).toHaveBeenCalledOnce()
    },
  )

  it('opens no session when completing a pending sign-up fails', async () => {
    apiMocks.oauthSignUp.mockRejectedValue(new Error('expired'))
    const store = useAuthStore()

    await expect(store.completeOAuthSignUp('google', 'pending', '2026-12-06')).rejects.toThrow(
      'expired',
    )

    expect(store.isAuth).toBe(false)
    expect(userStore.loadUser).not.toHaveBeenCalled()
  })

  it('completes a pending sign-up even when the profile of the new account cannot be loaded', async () => {
    apiMocks.oauthSignUp.mockResolvedValue({ user_id: 1 })
    userStore.loadUser.mockRejectedValue(new Error('Network unavailable'))
    const store = useAuthStore()

    await expect(
      store.completeOAuthSignUp('google', 'pending', '2026-12-06'),
    ).resolves.toBeUndefined()

    expect(store.isAuth).toBe(true)
    expect(userStore.loadUser).toHaveBeenCalledOnce()
  })

  it.each(['email', 'Google', 'Microsoft'])(
    'allows %s login after an anonymous check',
    async (method) => {
      await navigate('/')
      userStore.loadUser.mockResolvedValue(undefined)
      const store = useAuthStore()

      if (method === 'email') {
        apiMocks.signIn.mockResolvedValue({ user_id: 1 })
        await store.signIn({ email: 'user@example.com', password: 'password' })
      } else if (method === 'Google') {
        apiMocks.googleLogin.mockResolvedValue({ user_id: 1 })
        await store.loginWithGoogle('code', 'google.signed-state')
        expect(apiMocks.googleLogin).toHaveBeenCalledWith({
          code: 'code',
          state: 'google.signed-state',
        })
      } else {
        apiMocks.microsoftLogin.mockResolvedValue({ user_id: 1 })
        await store.loginWithMicrosoft('code', 'microsoft.signed-state')
        expect(apiMocks.microsoftLogin).toHaveBeenCalledWith({
          code: 'code',
          state: 'microsoft.signed-state',
        })
      }
      const next = await navigate('/dashboard', { requireAuth: true })

      expect(store.isAuth).toBe(true)
      expect(next).toHaveBeenCalledWith()
      expect(userStore.loadUser).toHaveBeenCalledTimes(2)

      await store.logout()
      await navigate('/sign-in')
      expect(store.isAuth).toBe(false)
      expect(userStore.resetUser).toHaveBeenCalledOnce()
      expect(userStore.loadUser).toHaveBeenCalledTimes(2)
    },
  )

  it('does not check a session after an explicit logout before initial navigation', async () => {
    await useAuthStore().logout()

    await navigate('/')

    expect(useAuthStore().isAuth).toBe(false)
    expect(userStore.loadUser).not.toHaveBeenCalled()
  })

  it('preserves login when an earlier session check fails afterward', async () => {
    let rejectCheck = (_error: Error) => {}
    userStore.loadUser.mockReturnValueOnce(
      new Promise<void>((_resolve, reject) => {
        rejectCheck = reject
      }),
    )
    const store = useAuthStore()
    const navigation = navigate('/')
    apiMocks.signIn.mockResolvedValue({ user_id: 1 })
    userStore.loadUser.mockResolvedValue(undefined)

    await store.signIn({ email: 'user@example.com', password: 'password' })
    rejectCheck(new Error('Unauthorized'))
    await navigation

    expect(store.isAuth).toBe(true)
    const next = await navigate('/dashboard', { requireAuth: true })
    expect(next).toHaveBeenCalledWith()
    expect(userStore.loadUser).toHaveBeenCalledTimes(2)
  })

  it('does not restore authentication when an initial check completes after logout', async () => {
    let resolveCheck = () => {}
    userStore.loadUser.mockReturnValue(
      new Promise<void>((resolve) => {
        resolveCheck = resolve
      }),
    )
    const store = useAuthStore()
    const navigation = navigate('/')

    await store.logout()
    resolveCheck()
    await navigation

    expect(store.isAuth).toBe(false)
    await navigate('/sign-in')
    expect(userStore.loadUser).toHaveBeenCalledOnce()
  })
})

describe('abandoned provider sign-up', () => {
  beforeEach(() => {
    setActivePinia(createPinia())
    vi.resetAllMocks()
    sessionStorage.clear()
    userStore.loadUser.mockResolvedValue(undefined)
    storePendingOAuthSignUp('google', {
      detail: 'Accept',
      signup_token: 'pending',
      email: 'new@example.com',
    })
  })

  it.each(['email', 'Google', 'Microsoft'])(
    'is dropped by a successful %s sign-in',
    async (method) => {
      const store = useAuthStore()

      if (method === 'email') {
        apiMocks.signIn.mockResolvedValue({ user_id: 1 })
        await store.signIn({ email: 'user@example.com', password: 'password' })
      } else if (method === 'Google') {
        apiMocks.googleLogin.mockResolvedValue({ user_id: 1 })
        await store.loginWithGoogle('code', 'google.signed-state')
      } else {
        apiMocks.microsoftLogin.mockResolvedValue({ user_id: 1 })
        await store.loginWithMicrosoft('code', 'microsoft.signed-state')
      }

      expect(store.isAuth).toBe(true)
      expect(getPendingOAuthSignUp()).toBeNull()
    },
  )

  it('is dropped by a sign-in whose profile cannot be loaded afterwards', async () => {
    apiMocks.signIn.mockResolvedValue({ user_id: 1 })
    userStore.loadUser.mockRejectedValue(new Error('Network unavailable'))

    await expect(
      useAuthStore().signIn({ email: 'user@example.com', password: 'password' }),
    ).rejects.toThrow('Network unavailable')

    expect(getPendingOAuthSignUp()).toBeNull()
  })

  it('is kept when the sign-in is refused', async () => {
    apiMocks.signIn.mockRejectedValue(new Error('Invalid email or password'))

    await expect(
      useAuthStore().signIn({ email: 'user@example.com', password: 'password' }),
    ).rejects.toThrow('Invalid email or password')

    expect(getPendingOAuthSignUp()).not.toBeNull()
  })

  it('is dropped once the sign-up is completed', async () => {
    apiMocks.oauthSignUp.mockResolvedValue({ user_id: 1 })

    await useAuthStore().completeOAuthSignUp('google', 'pending', '2026-12-06')

    expect(getPendingOAuthSignUp()).toBeNull()
  })

  it('is kept for another attempt when completing the sign-up fails', async () => {
    apiMocks.oauthSignUp.mockRejectedValue(new Error('expired'))

    await expect(
      useAuthStore().completeOAuthSignUp('google', 'pending', '2026-12-06'),
    ).rejects.toThrow('expired')

    expect(getPendingOAuthSignUp()).not.toBeNull()
  })

  it('is dropped when the session is cleared', () => {
    useAuthStore().clearSession()

    expect(getPendingOAuthSignUp()).toBeNull()
  })

  it('is dropped on logout', async () => {
    await useAuthStore().logout()

    expect(apiMocks.logout).toHaveBeenCalledOnce()
    expect(getPendingOAuthSignUp()).toBeNull()
  })
})
