import { flushPromises, mount } from '@vue/test-utils'
import { afterEach, beforeEach, describe, expect, it, vi } from 'vitest'
import PrimeVue from 'primevue/config'
import Button from 'primevue/button'
import Message from 'primevue/message'
import type { ITerms } from '@/lib/api/api.interfaces'
import AuthorizationWrapper from '../AuthorizationWrapper.vue'

const TERMS: ITerms = {
  version: '2026-12-06',
  terms_url: 'https://example.com/terms',
  privacy_policy_url: 'https://example.com/privacy',
}
const PENDING_SIGN_UP_KEY = 'pending-oauth-sign-up'

const mocks = vi.hoisted(() => ({
  loginWithGoogle: vi.fn(),
  loginWithMicrosoft: vi.fn(),
  loadUser: vi.fn(),
  push: vi.fn(),
  replace: vi.fn(),
}))
const termsStore = vi.hoisted(() => ({
  terms: null as ITerms | null,
  loadTerms: vi.fn(),
}))

vi.mock('@/stores/auth', () => ({ useAuthStore: () => mocks }))
vi.mock('@/stores/user', () => ({ useUserStore: () => mocks }))
vi.mock('@/stores/terms', () => ({ useTermsStore: () => termsStore }))
vi.mock('vue-router', () => ({
  useRoute: () => ({ query: {} }),
  useRouter: () => ({ push: mocks.push, replace: mocks.replace }),
}))

function renderCallback(query: string, hideSso = true) {
  window.history.replaceState({}, '', `/sign-in?${query}`)
  return mount(AuthorizationWrapper, {
    props: { title: 'Sign in', image: 'image.svg', hideSso },
    global: {
      plugins: [PrimeVue],
      components: { DMessage: Message },
      stubs: { 'd-button': true },
    },
  })
}

function renderPage(hideSso = false) {
  window.history.replaceState({}, '', '/sign-in')
  return mount(AuthorizationWrapper, {
    props: { title: 'Sign in', image: 'image.svg', hideSso },
    global: {
      plugins: [PrimeVue],
      components: { DMessage: Message, DButton: Button },
    },
  })
}

describe('OAuth callback', () => {
  beforeEach(() => {
    vi.resetAllMocks()
    sessionStorage.clear()
    termsStore.terms = null
  })

  afterEach(() => {
    window.history.replaceState({}, '', '/')
    vi.restoreAllMocks()
  })

  it.each(['google', 'microsoft'])('forwards the full %s state', async (provider) => {
    const state = `${provider}.signed.state.token`
    const wrapper = renderCallback(new URLSearchParams({ code: 'code', state }).toString())
    await flushPromises()

    const login = provider === 'google' ? mocks.loginWithGoogle : mocks.loginWithMicrosoft
    const other = provider === 'google' ? mocks.loginWithMicrosoft : mocks.loginWithGoogle
    expect(login).toHaveBeenCalledExactlyOnceWith('code', state)
    expect(other).not.toHaveBeenCalled()
    expect(mocks.loadUser).toHaveBeenCalledOnce()
    expect(mocks.push).toHaveBeenCalledWith({ name: 'home' })
    wrapper.unmount()
  })

  it.each(['code=code', 'code=code&state=unknown.token', 'state=google.token'])(
    'ignores an incomplete or unknown callback: %s',
    async (query) => {
      const wrapper = renderCallback(query)
      await flushPromises()

      expect(mocks.loginWithGoogle).not.toHaveBeenCalled()
      expect(mocks.loginWithMicrosoft).not.toHaveBeenCalled()
      expect(mocks.loadUser).not.toHaveBeenCalled()
      expect(mocks.push).not.toHaveBeenCalled()
      wrapper.unmount()
    },
  )

  it.each(['google', 'microsoft'])(
    'shows a failed %s exchange without navigating',
    async (provider) => {
      const login = provider === 'google' ? mocks.loginWithGoogle : mocks.loginWithMicrosoft
      login.mockRejectedValueOnce(new Error('invalid_grant'))
      vi.spyOn(console, 'error').mockImplementation(() => {})
      const wrapper = renderCallback(`code=code&state=${provider}`, false)
      await flushPromises()

      expect(login).toHaveBeenCalledExactlyOnceWith('code', provider)
      expect(wrapper.getComponent(Message).text()).toBe('invalid_grant')
      expect(mocks.loadUser).not.toHaveBeenCalled()
      expect(mocks.push).not.toHaveBeenCalled()
      wrapper.unmount()
    },
  )

  it.each([
    {
      error: { response: { data: { detail: 'Sign in failed' } } },
      message: 'Sign in failed',
    },
    { error: undefined, message: 'Unable to sign in. Please try again.' },
  ])('shows an exchange error with a usable message: $message', async ({ error, message }) => {
    mocks.loginWithGoogle.mockRejectedValueOnce(error)
    vi.spyOn(console, 'error').mockImplementation(() => {})
    const wrapper = renderCallback('code=code&state=google.signed.state', false)
    await flushPromises()

    expect(wrapper.getComponent(Message).text()).toBe(message)
    expect(mocks.loadUser).not.toHaveBeenCalled()
    expect(mocks.push).not.toHaveBeenCalled()
    wrapper.unmount()
  })

  it('shows an error when loading the user after an exchange fails', async () => {
    mocks.loadUser.mockRejectedValueOnce(new Error('Unable to load user'))
    vi.spyOn(console, 'error').mockImplementation(() => {})
    const wrapper = renderCallback('code=code&state=google.signed.state', false)
    await flushPromises()

    expect(mocks.loginWithGoogle).toHaveBeenCalledOnce()
    expect(wrapper.getComponent(Message).text()).toBe('Unable to load user')
    expect(mocks.push).not.toHaveBeenCalled()
    wrapper.unmount()
  })
})

describe('Terms on the wrapper', () => {
  beforeEach(() => {
    vi.resetAllMocks()
    sessionStorage.clear()
    termsStore.terms = null
  })

  afterEach(() => {
    window.history.replaceState({}, '', '/')
    vi.restoreAllMocks()
  })

  it('loads the Terms for the page without implying acceptance by continuing', () => {
    termsStore.terms = TERMS
    const wrapper = renderPage()

    expect(termsStore.loadTerms).toHaveBeenCalledOnce()
    expect(
      wrapper
        .findAllComponents(Button)
        .map((button) => button.text())
        .filter((label) => label.includes('with')),
    ).toEqual(['Continue with Google', 'Continue with Microsoft'])
    expect(wrapper.text()).not.toMatch(/agree/i)
    expect(wrapper.findAll('a')).toHaveLength(0)
    wrapper.unmount()
  })

  it.each(['google', 'microsoft'])(
    'takes a %s identity without an account to the Terms step',
    async (provider) => {
      const login = provider === 'google' ? mocks.loginWithGoogle : mocks.loginWithMicrosoft
      login.mockResolvedValueOnce({
        detail: 'Accept the Terms of Service to create your account',
        signup_token: 'pending-token',
        email: 'new@example.com',
      })
      const state = `${provider}.signed.state.token`
      const wrapper = renderCallback(new URLSearchParams({ code: 'code', state }).toString())
      await flushPromises()

      expect(JSON.parse(sessionStorage.getItem(PENDING_SIGN_UP_KEY) ?? 'null')).toEqual({
        provider,
        signup_token: 'pending-token',
        email: 'new@example.com',
      })
      expect(mocks.replace).toHaveBeenCalledExactlyOnceWith({ name: 'sign-up-terms' })
      expect(mocks.loadUser).not.toHaveBeenCalled()
      expect(mocks.push).not.toHaveBeenCalled()
      wrapper.unmount()
    },
  )

  it('leaves no pending sign-up behind when an existing account signs in', async () => {
    const wrapper = renderCallback('code=code&state=google.signed.state')
    await flushPromises()

    expect(sessionStorage.getItem(PENDING_SIGN_UP_KEY)).toBeNull()
    expect(mocks.replace).not.toHaveBeenCalled()
    expect(mocks.push).toHaveBeenCalledWith({ name: 'home' })
    wrapper.unmount()
  })
})
