import { mount } from '@vue/test-utils'
import { afterEach, beforeEach, describe, expect, it, vi } from 'vitest'
import PrimeVue from 'primevue/config'
import { Form } from '@primevue/forms'
import Button from 'primevue/button'
import FloatLabel from 'primevue/floatlabel'
import IconField from 'primevue/iconfield'
import InputIcon from 'primevue/inputicon'
import InputText from 'primevue/inputtext'
import Message from 'primevue/message'
import Password from 'primevue/password'
import type { ITerms } from '@/lib/api/api.interfaces'
import SignInPage from './SignInPage.vue'

const TERMS: ITerms = {
  version: '2026-12-06',
  terms_url: 'https://example.com/terms',
  privacy_policy_url: 'https://example.com/privacy',
}

const termsStore = vi.hoisted(() => ({ terms: null as ITerms | null }))

vi.mock('@/stores/auth', () => ({ useAuthStore: () => ({}) }))
vi.mock('@/stores/terms', () => ({ useTermsStore: () => termsStore }))
vi.mock('vue-router', () => ({
  useRouter: () => ({ push: vi.fn() }),
  useRoute: () => ({ query: {} }),
}))

function mountPage() {
  return mount(SignInPage, {
    global: {
      plugins: [PrimeVue],
      components: {
        DForm: Form,
        DButton: Button,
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

describe('SignInPage', () => {
  let page: ReturnType<typeof mountPage> | undefined

  beforeEach(() => {
    termsStore.terms = null
  })

  afterEach(() => {
    page?.unmount()
  })

  it('links the Terms and the Privacy Policy without implying acceptance', () => {
    termsStore.terms = TERMS
    page = mountPage()

    const links = page.get('.legal').findAll('a')
    expect(links.map((link) => [link.text(), link.attributes('href')])).toEqual([
      ['Terms of Service', TERMS.terms_url],
      ['Privacy Policy', TERMS.privacy_policy_url],
    ])
    expect(page.text()).not.toMatch(/agree/i)
    expect(page.find('input[type="checkbox"]').exists()).toBe(false)
  })

  it('shows no legal links when no Terms are set up', () => {
    page = mountPage()

    expect(page.find('.legal').exists()).toBe(false)
  })
})
