import { enableAutoUnmount, flushPromises, mount } from '@vue/test-utils'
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
import SignInPage from './SignInPage.vue'

const { signIn, push } = vi.hoisted(() => ({ signIn: vi.fn(), push: vi.fn() }))

vi.mock('@/stores/auth', () => ({ useAuthStore: () => ({ signIn }) }))
vi.mock('vue-router', () => ({
  useRouter: () => ({ push }),
  useRoute: () => ({ query: {} }),
}))

enableAutoUnmount(afterEach)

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
        AuthorizationWrapper: { template: '<div><slot name="form" /><slot name="footer" /></div>' },
        RouterLink: { template: '<a><slot /></a>' },
      },
    },
  })
}

describe('SignInPage', () => {
  beforeEach(() => {
    signIn.mockReset()
    push.mockReset()
  })

  it('shows the wait time instead of the error text when sign-in is rate limited', async () => {
    signIn.mockRejectedValue({
      message: 'Request failed with status code 429',
      response: {
        status: 429,
        headers: { 'retry-after': '40' },
        data: { detail: 'Too many authentication attempts' },
      },
    })
    const wrapper = mountPage()

    await wrapper.get('input[name="email"]').setValue('ann@example.com')
    await wrapper.get('input[name="password"]').setValue('correct-password')
    await wrapper.get('form').trigger('submit')
    await flushPromises()

    expect(signIn).toHaveBeenCalledExactlyOnceWith({
      email: 'ann@example.com',
      password: 'correct-password',
    })
    expect(wrapper.text()).toContain('Too many requests. Try again in 40 seconds.')
    expect(wrapper.text()).not.toContain('Too many authentication attempts')
    expect(push).not.toHaveBeenCalled()
  })
})
