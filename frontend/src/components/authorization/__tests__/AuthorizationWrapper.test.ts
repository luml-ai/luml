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
const SHOWN_TERMS_KEY = 'shown-terms-version'

const mocks = vi.hoisted(() => ({
  loginWithGoogle: vi.fn(),
  loginWithMicrosoft: vi.fn(),
  loadUser: vi.fn(),
  push: vi.fn(),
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
  useRouter: () => ({ push: mocks.push }),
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

function renderPage(hideSso = false, signUpLabel?: string) {
  window.history.replaceState({}, '', '/sign-in')
  return mount(AuthorizationWrapper, {
    props: { title: 'Sign in', image: 'image.svg', hideSso, signUpLabel },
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
    expect(login).toHaveBeenCalledExactlyOnceWith('code', state, undefined)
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

      expect(login).toHaveBeenCalledExactlyOnceWith('code', provider, undefined)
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

describe('Terms notice', () => {
  beforeEach(() => {
    vi.resetAllMocks()
    sessionStorage.clear()
    termsStore.terms = null
  })

  afterEach(() => {
    window.history.replaceState({}, '', '/')
    vi.restoreAllMocks()
  })

  it.each([
    {
      page: 'sign-in',
      signUpLabel: undefined,
      text: 'By continuing with Google or Microsoft, you agree to our Terms of Service. Our Privacy Policy explains how we handle your data.',
    },
    {
      page: 'sign-up',
      signUpLabel: 'Sign up',
      text: 'By clicking “Sign up” or continuing with Google or Microsoft, you agree to our Terms of Service. Our Privacy Policy explains how we handle your data.',
    },
  ])('names the actions that accept the Terms on the $page page', ({ signUpLabel, text }) => {
    termsStore.terms = TERMS
    const wrapper = renderPage(false, signUpLabel)

    const notice = wrapper.get('.terms')
    expect(notice.text().replace(/\s+/g, ' ')).toBe(text)
    expect(
      wrapper
        .findAllComponents(Button)
        .map((button) => button.text())
        .filter((label) => label.includes('with')),
    ).toEqual(['Continue with Google', 'Continue with Microsoft'])
    expect(notice.findAll('a').map((link) => link.attributes('href'))).toEqual([
      TERMS.terms_url,
      TERMS.privacy_policy_url,
    ])
    expect(termsStore.loadTerms).toHaveBeenCalledOnce()
    wrapper.unmount()
  })

  it.each([
    { name: 'no Terms are set up', terms: null, hideSso: false },
    { name: 'the page cannot create an account', terms: TERMS, hideSso: true },
  ])('shows no notice when $name', ({ terms, hideSso }) => {
    termsStore.terms = terms
    const wrapper = renderPage(hideSso)

    expect(wrapper.find('.terms').exists()).toBe(false)
    wrapper.unmount()
  })

  it.each([
    { name: 'remembers the version shown', terms: TERMS, stored: TERMS.version },
    { name: 'forgets an earlier version when no notice is shown', terms: null, stored: null },
  ])('$name when a provider login starts', async ({ terms, stored }) => {
    vi.spyOn(console, 'error').mockImplementation(() => {})
    sessionStorage.setItem(SHOWN_TERMS_KEY, 'earlier-version')
    termsStore.terms = terms
    const wrapper = renderPage()

    await wrapper.findAllComponents(Button)[0].trigger('click')

    expect(sessionStorage.getItem(SHOWN_TERMS_KEY)).toBe(stored)
    wrapper.unmount()
  })

  it.each(['google', 'microsoft'])(
    'reports the version shown before the %s login once',
    async (provider) => {
      sessionStorage.setItem(SHOWN_TERMS_KEY, TERMS.version)
      const state = `${provider}.signed.state.token`
      const wrapper = renderCallback(new URLSearchParams({ code: 'code', state }).toString())
      await flushPromises()

      const login = provider === 'google' ? mocks.loginWithGoogle : mocks.loginWithMicrosoft
      expect(login).toHaveBeenCalledExactlyOnceWith('code', state, TERMS.version)
      expect(sessionStorage.getItem(SHOWN_TERMS_KEY)).toBeNull()
      wrapper.unmount()
    },
  )
})
