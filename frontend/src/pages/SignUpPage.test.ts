import { flushPromises, mount } from '@vue/test-utils'
import { afterEach, beforeEach, describe, expect, it, vi } from 'vitest'
import { reactive } from 'vue'
import PrimeVue from 'primevue/config'
import { Form } from '@primevue/forms'
import Button from 'primevue/button'
import Checkbox from 'primevue/checkbox'
import FloatLabel from 'primevue/floatlabel'
import IconField from 'primevue/iconfield'
import InputIcon from 'primevue/inputicon'
import InputText from 'primevue/inputtext'
import Message from 'primevue/message'
import Password from 'primevue/password'
import type { ITerms } from '@/lib/api/api.interfaces'
import SignUpPage from './SignUpPage.vue'

const TERMS: ITerms = {
  version: '2026-12-06',
  terms_url: 'https://example.com/terms',
  privacy_policy_url: 'https://example.com/privacy',
}
const NEXT_TERMS: ITerms = { ...TERMS, version: '2027-03-01' }
const ACCEPTANCE_REQUIRED = 'Accept the Terms of Service to continue.'

const signUp = vi.hoisted(() => vi.fn())
const push = vi.hoisted(() => vi.fn())
const termsStore = reactive({
  terms: null as ITerms | null,
  reloadTerms: vi.fn(),
})

vi.mock('@/stores/auth', () => ({ useAuthStore: () => ({ signUp }) }))
vi.mock('@/stores/terms', () => ({ useTermsStore: () => termsStore }))
vi.mock('vue-router', () => ({
  useRouter: () => ({ push }),
  useRoute: () => ({ query: {} }),
}))

function mountPage() {
  return mount(SignUpPage, {
    attachTo: document.body,
    global: {
      plugins: [PrimeVue],
      components: {
        DForm: Form,
        DButton: Button,
        DCheckbox: Checkbox,
        DFloatLabel: FloatLabel,
        DIconField: IconField,
        DInputIcon: InputIcon,
        DInputText: InputText,
        DMessage: Message,
        DPassword: Password,
      },
      stubs: {
        AuthorizationWrapper: {
          template: '<div><slot name="form" /><slot name="footer" /></div>',
        },
        RouterLink: { template: '<a><slot /></a>' },
      },
    },
  })
}

type Page = ReturnType<typeof mountPage>

async function fillAndSubmit(page: Page, { accept = false } = {}) {
  await page.get('input[name="username"]').setValue('Test User')
  await page.get('input[name="email"]').setValue('user@example.com')
  await page.get('input[name="password"]').setValue('long-enough-password')
  if (accept) await page.get('input[type="checkbox"]').setValue(true)
  await page.get('form').trigger('submit')
  await flushPromises()
}

describe('SignUpPage', () => {
  let page: Page | undefined

  beforeEach(() => {
    vi.resetAllMocks()
    termsStore.terms = null
  })

  afterEach(() => {
    page?.unmount()
    localStorage.clear()
  })

  it('asks for the Terms with an unticked checkbox and links the Privacy Policy', () => {
    termsStore.terms = TERMS
    page = mountPage()

    const checkboxes = page.findAll<HTMLInputElement>('input[type="checkbox"]')
    expect(checkboxes).toHaveLength(1)
    expect(checkboxes[0].element.checked).toBe(false)
    expect(checkboxes[0].attributes('aria-required')).toBe('true')
    const label = page.get(`label[for="${checkboxes[0].attributes('id')}"]`)
    expect(label.text().replace(/\s+/g, ' ')).toBe('I accept the Terms of Service')
    expect(label.get('a').attributes('href')).toBe(TERMS.terms_url)
    const privacy = page.get('.privacy')
    expect(privacy.text().replace(/\s+/g, ' ')).toBe(
      'Our Privacy Policy explains how we handle your data.',
    )
    expect(privacy.get('a').attributes('href')).toBe(TERMS.privacy_policy_url)
    expect(page.text()).not.toMatch(/you agree/i)
  })

  it('does not sign up until the Terms are accepted', async () => {
    termsStore.terms = TERMS
    page = mountPage()

    await fillAndSubmit(page)

    expect(signUp).not.toHaveBeenCalled()
    expect(push).not.toHaveBeenCalled()
    expect(page.text()).toContain(ACCEPTANCE_REQUIRED)

    await page.get('input[type="checkbox"]').setValue(true)

    expect(page.text()).not.toContain(ACCEPTANCE_REQUIRED)
  })

  it('signs up with the accepted Terms version', async () => {
    termsStore.terms = TERMS
    page = mountPage()

    await fillAndSubmit(page, { accept: true })

    expect(signUp).toHaveBeenCalledExactlyOnceWith({
      full_name: 'Test User',
      email: 'user@example.com',
      password: 'long-enough-password',
      terms_version: TERMS.version,
    })
    expect(push).toHaveBeenCalledExactlyOnceWith({ name: 'email-check', query: {} })
  })

  it('signs up as before when no Terms are set up', async () => {
    page = mountPage()

    expect(page.find('input[type="checkbox"]').exists()).toBe(false)
    await fillAndSubmit(page)

    expect(signUp).toHaveBeenCalledExactlyOnceWith({
      full_name: 'Test User',
      email: 'user@example.com',
      password: 'long-enough-password',
    })
  })

  it.each([
    { name: 'keeps the acceptance of unchanged Terms', next: TERMS, accepted: true },
    { name: 'asks again when the Terms have changed', next: NEXT_TERMS, accepted: false },
  ])('$name after a refused sign-up', async ({ next, accepted }) => {
    termsStore.terms = TERMS
    signUp.mockRejectedValueOnce({ response: { data: { detail: 'Sign-up was refused' } } })
    termsStore.reloadTerms.mockImplementationOnce(async () => {
      termsStore.terms = next
    })
    page = mountPage()

    await fillAndSubmit(page, { accept: true })

    expect(page.text()).toContain('Sign-up was refused')
    expect(termsStore.reloadTerms).toHaveBeenCalledOnce()
    expect(page.get<HTMLInputElement>('input[type="checkbox"]').element.checked).toBe(accepted)
    expect(push).not.toHaveBeenCalled()
  })

  it('asks again when the Terms change after the box was ticked', async () => {
    termsStore.terms = TERMS
    page = mountPage()
    await page.get('input[type="checkbox"]').setValue(true)

    termsStore.terms = NEXT_TERMS
    await flushPromises()
    await fillAndSubmit(page)

    expect(page.get<HTMLInputElement>('input[type="checkbox"]').element.checked).toBe(false)
    expect(signUp).not.toHaveBeenCalled()
    expect(page.text()).toContain(ACCEPTANCE_REQUIRED)
  })
})
