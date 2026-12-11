import { flushPromises, mount } from '@vue/test-utils'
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
import SignUpPage from './SignUpPage.vue'

const TERMS: ITerms = {
  version: '2026-12-06',
  terms_url: 'https://example.com/terms',
  privacy_policy_url: 'https://example.com/privacy',
}

const signUp = vi.hoisted(() => vi.fn())
const termsStore = vi.hoisted(() => ({ terms: null as ITerms | null }))

vi.mock('@/stores/auth', () => ({ useAuthStore: () => ({ signUp }) }))
vi.mock('@/stores/terms', () => ({ useTermsStore: () => termsStore }))
vi.mock('vue-router', () => ({
  useRouter: () => ({ push: vi.fn() }),
  useRoute: () => ({ query: {} }),
}))

async function submitSignUp() {
  const wrapper = mount(SignUpPage, {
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
  await wrapper.get('input[name="username"]').setValue('Test User')
  await wrapper.get('input[name="email"]').setValue('user@example.com')
  await wrapper.get('input[name="password"]').setValue('long-enough-password')
  await wrapper.get('form').trigger('submit')
  await flushPromises()
  return wrapper
}

describe('SignUpPage', () => {
  let wrapper: Awaited<ReturnType<typeof submitSignUp>> | undefined

  beforeEach(() => {
    vi.resetAllMocks()
    termsStore.terms = null
  })

  afterEach(() => {
    wrapper?.unmount()
    localStorage.clear()
  })

  it('reports the Terms version shown next to the form', async () => {
    termsStore.terms = TERMS

    wrapper = await submitSignUp()

    expect(signUp).toHaveBeenCalledExactlyOnceWith({
      full_name: 'Test User',
      email: 'user@example.com',
      password: 'long-enough-password',
      terms_version: TERMS.version,
    })
  })

  it('reports no Terms version when none was shown', async () => {
    wrapper = await submitSignUp()

    expect(signUp).toHaveBeenCalledExactlyOnceWith({
      full_name: 'Test User',
      email: 'user@example.com',
      password: 'long-enough-password',
    })
  })
})
