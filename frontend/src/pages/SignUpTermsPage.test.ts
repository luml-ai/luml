import { flushPromises, mount } from '@vue/test-utils'
import { afterEach, beforeEach, describe, expect, it, vi } from 'vitest'
import { reactive } from 'vue'
import PrimeVue from 'primevue/config'
import Button from 'primevue/button'
import Checkbox from 'primevue/checkbox'
import Message from 'primevue/message'
import type { ITerms } from '@/lib/api/api.interfaces'
import SignUpTermsPage from './SignUpTermsPage.vue'

const TERMS: ITerms = {
  version: '2026-12-06',
  terms_url: 'https://example.com/terms',
  privacy_policy_url: 'https://example.com/privacy',
}
const NEXT_TERMS: ITerms = { ...TERMS, version: '2027-03-01' }
const PENDING_SIGN_UP_KEY = 'pending-oauth-sign-up'
const REDIRECT_KEY = 'auth-redirect'
const PENDING = { provider: 'google', signup_token: 'pending-token', email: 'new@example.com' }

const completeOAuthSignUp = vi.hoisted(() => vi.fn())
const router = vi.hoisted(() => ({ push: vi.fn(), replace: vi.fn() }))
const termsStore = reactive({
  terms: null as ITerms | null,
  loadTerms: vi.fn(),
  reloadTerms: vi.fn(),
})

vi.mock('@/stores/auth', () => ({ useAuthStore: () => ({ completeOAuthSignUp }) }))
vi.mock('@/stores/terms', () => ({ useTermsStore: () => termsStore }))
vi.mock('vue-router', () => ({ useRouter: () => router }))

async function mountPage() {
  const page = mount(SignUpTermsPage, {
    attachTo: document.body,
    global: {
      plugins: [PrimeVue],
      components: { DButton: Button, DCheckbox: Checkbox, DMessage: Message },
      stubs: {
        AuthorizationWrapper: {
          props: ['title', 'subTitle'],
          template: '<div><p class="sub-title">{{ subTitle }}</p><slot name="form" /></div>',
        },
      },
    },
  })
  await flushPromises()
  return page
}

type Page = Awaited<ReturnType<typeof mountPage>>

function button(page: Page, label: string) {
  const found = page.findAllComponents(Button).find((item) => item.text() === label)
  if (!found) throw new Error(`No button labelled ${label}`)
  return found
}

async function accept(page: Page) {
  await page.get('input[type="checkbox"]').setValue(true)
  await page.get('form').trigger('submit')
  await flushPromises()
}

describe('SignUpTermsPage', () => {
  let page: Page | undefined

  beforeEach(() => {
    vi.resetAllMocks()
    sessionStorage.setItem(PENDING_SIGN_UP_KEY, JSON.stringify(PENDING))
    termsStore.terms = TERMS
  })

  afterEach(() => {
    page?.unmount()
    sessionStorage.clear()
    localStorage.clear()
  })

  it('shows the Terms checkbox unticked for the account that does not exist yet', async () => {
    page = await mountPage()

    expect(page.get('.sub-title').text()).toContain(PENDING.email)
    const checkbox = page.get<HTMLInputElement>('input[type="checkbox"]')
    expect(checkbox.element.checked).toBe(false)
    expect(
      page
        .get(`label[for="${checkbox.attributes('id')}"]`)
        .text()
        .replace(/\s+/g, ' '),
    ).toBe('I accept the Terms of Service')
    expect(page.findAll('a').map((link) => link.attributes('href'))).toEqual([
      TERMS.terms_url,
      TERMS.privacy_policy_url,
    ])
    expect(router.replace).not.toHaveBeenCalled()
  })

  it('creates no account until the Terms are accepted', async () => {
    page = await mountPage()

    await page.get('form').trigger('submit')
    await flushPromises()

    expect(completeOAuthSignUp).not.toHaveBeenCalled()
    expect(page.text()).toContain('Accept the Terms of Service to continue.')
    expect(sessionStorage.getItem(PENDING_SIGN_UP_KEY)).not.toBeNull()
  })

  it.each([
    { name: 'home', redirect: null, target: { name: 'home' } },
    {
      name: 'the invitation that started the sign-up',
      redirect: '/invitations',
      target: '/invitations',
    },
  ])(
    'creates the account with the accepted version and opens $name',
    async ({ redirect, target }) => {
      if (redirect) localStorage.setItem(REDIRECT_KEY, redirect)
      page = await mountPage()

      await accept(page)

      expect(completeOAuthSignUp).toHaveBeenCalledExactlyOnceWith(
        'google',
        'pending-token',
        TERMS.version,
      )
      expect(router.push).toHaveBeenCalledExactlyOnceWith(target)
      expect(sessionStorage.getItem(PENDING_SIGN_UP_KEY)).toBeNull()
      expect(localStorage.getItem(REDIRECT_KEY)).toBeNull()
    },
  )

  it.each([
    { name: 'keeps the acceptance of unchanged Terms', next: TERMS, accepted: true },
    { name: 'asks again when the Terms have changed', next: NEXT_TERMS, accepted: false },
  ])('$name after a refused request', async ({ next, accepted }) => {
    completeOAuthSignUp.mockRejectedValueOnce({
      response: { data: { detail: 'The sign-up session is invalid or has expired.' } },
    })
    termsStore.reloadTerms.mockImplementationOnce(async () => {
      termsStore.terms = next
    })
    page = await mountPage()

    await accept(page)

    expect(page.text()).toContain('The sign-up session is invalid or has expired.')
    expect(page.get<HTMLInputElement>('input[type="checkbox"]').element.checked).toBe(accepted)
    expect(router.push).not.toHaveBeenCalled()
    expect(sessionStorage.getItem(PENDING_SIGN_UP_KEY)).not.toBeNull()
  })

  it.each([
    { name: 'the sign-in page', redirect: null, query: {} },
    {
      name: 'the sign-in page of the invitation',
      redirect: '/invitations',
      query: { redirect: '/invitations' },
    },
  ])('drops the pending sign-up on cancel and returns to $name', async ({ redirect, query }) => {
    if (redirect) localStorage.setItem(REDIRECT_KEY, redirect)
    page = await mountPage()

    await button(page, 'Cancel').trigger('click')

    expect(completeOAuthSignUp).not.toHaveBeenCalled()
    expect(sessionStorage.getItem(PENDING_SIGN_UP_KEY)).toBeNull()
    expect(localStorage.getItem(REDIRECT_KEY)).toBeNull()
    expect(router.push).toHaveBeenCalledExactlyOnceWith({ name: 'sign-in', query })
  })

  it.each([
    { name: 'nothing is pending', stored: null },
    { name: 'the stored sign-up is damaged', stored: '{"provider":"github"}' },
  ])('returns to sign-in when $name', async ({ stored }) => {
    if (stored) sessionStorage.setItem(PENDING_SIGN_UP_KEY, stored)
    else sessionStorage.removeItem(PENDING_SIGN_UP_KEY)

    page = await mountPage()

    expect(router.replace).toHaveBeenCalledExactlyOnceWith({ name: 'sign-in' })
    await page.get('form').trigger('submit')
    expect(completeOAuthSignUp).not.toHaveBeenCalled()
  })

  it('cannot create the account while the Terms are unavailable', async () => {
    termsStore.terms = null
    page = await mountPage()

    expect(page.find('input[type="checkbox"]').exists()).toBe(false)
    expect(button(page, 'Create account').attributes('disabled')).toBeDefined()
    expect(page.text()).toContain('Unable to load the Terms of Service.')
    await page.get('form').trigger('submit')
    expect(completeOAuthSignUp).not.toHaveBeenCalled()
  })

  it('asks again when the Terms change after the box was ticked', async () => {
    page = await mountPage()
    await page.get('input[type="checkbox"]').setValue(true)

    termsStore.terms = NEXT_TERMS
    await flushPromises()
    await page.get('form').trigger('submit')
    await flushPromises()

    expect(page.get<HTMLInputElement>('input[type="checkbox"]').element.checked).toBe(false)
    expect(completeOAuthSignUp).not.toHaveBeenCalled()
    expect(page.text()).toContain('Accept the Terms of Service to continue.')
  })
})
