import { flushPromises, mount } from '@vue/test-utils'
import { afterEach, beforeEach, describe, expect, it, vi } from 'vitest'
import { reactive } from 'vue'
import type { ITerms } from '@/lib/api/api.interfaces'
import TermsAcceptanceDialog from './TermsAcceptanceDialog.vue'

const TERMS: ITerms = {
  version: '2026-12-06',
  terms_url: 'https://example.com/terms',
  privacy_policy_url: 'https://example.com/privacy',
}

const mocks = vi.hoisted(() => ({
  acceptTerms: vi.fn(),
  loadUser: vi.fn(),
  logout: vi.fn(),
  loadTerms: vi.fn(),
  reloadTerms: vi.fn(),
}))
const userStore = reactive({ isTermsAcceptanceRequired: false, loadUser: mocks.loadUser })
const termsStore = reactive({
  terms: null as ITerms | null,
  loadTerms: mocks.loadTerms,
  reloadTerms: mocks.reloadTerms,
})

vi.mock('@/lib/api', () => ({ api: { acceptTerms: mocks.acceptTerms } }))
vi.mock('@/stores/auth', () => ({ useAuthStore: () => ({ logout: mocks.logout }) }))
vi.mock('@/stores/user', () => ({ useUserStore: () => userStore }))
vi.mock('@/stores/terms', () => ({ useTermsStore: () => termsStore }))

const mounted: ReturnType<typeof mount>[] = []

const mountDialog = () => {
  const wrapper = mount(TermsAcceptanceDialog, {
    global: {
      stubs: {
        Dialog: {
          name: 'Dialog',
          props: ['visible', 'closable', 'closeOnEscape'],
          template: '<div v-if="visible" class="dialog"><slot /><slot name="footer" /></div>',
        },
        Button: {
          props: ['label', 'disabled', 'loading'],
          emits: ['click'],
          template:
            '<button :disabled="disabled || loading" @click="$emit(\'click\')">{{ label }}</button>',
        },
        Message: { template: '<div class="message"><slot /></div>' },
      },
    },
  })
  mounted.push(wrapper)
  return wrapper
}

const findButton = (wrapper: ReturnType<typeof mountDialog>, label: string) => {
  const button = wrapper.findAll('button').find((item) => item.text() === label)
  if (!button) throw new Error(`Button "${label}" not found`)
  return button
}

describe('TermsAcceptanceDialog', () => {
  beforeEach(() => {
    vi.resetAllMocks()
    userStore.isTermsAcceptanceRequired = true
    termsStore.terms = TERMS
  })

  afterEach(() => {
    mounted.splice(0).forEach((wrapper) => wrapper.unmount())
  })

  it('stays hidden for a user who has accepted the current Terms', () => {
    userStore.isTermsAcceptanceRequired = false
    const wrapper = mountDialog()

    expect(wrapper.find('.dialog').exists()).toBe(false)
    expect(mocks.loadTerms).not.toHaveBeenCalled()
  })

  it('waits for the Terms before asking', async () => {
    termsStore.terms = null
    const wrapper = mountDialog()

    expect(wrapper.find('.dialog').exists()).toBe(false)
    expect(mocks.loadTerms).toHaveBeenCalledOnce()

    termsStore.terms = TERMS
    await flushPromises()

    expect(wrapper.find('.dialog').exists()).toBe(true)
  })

  it('links the documents and cannot be dismissed', () => {
    const wrapper = mountDialog()

    expect(wrapper.findAll('a').map((link) => link.attributes('href'))).toEqual([
      TERMS.terms_url,
      TERMS.privacy_policy_url,
    ])
    expect(wrapper.findAll('button').map((button) => button.text())).toEqual([
      'Log out',
      'Accept and continue',
    ])
    expect(wrapper.findComponent({ name: 'Dialog' }).props()).toMatchObject({
      closable: false,
      closeOnEscape: false,
    })
  })

  it('records the acceptance of the version shown and reloads the user', async () => {
    mocks.acceptTerms.mockResolvedValue(undefined)
    mocks.loadUser.mockImplementation(async () => {
      userStore.isTermsAcceptanceRequired = false
    })
    const wrapper = mountDialog()

    await findButton(wrapper, 'Accept and continue').trigger('click')
    await flushPromises()

    expect(mocks.acceptTerms).toHaveBeenCalledExactlyOnceWith(TERMS.version)
    expect(mocks.loadUser).toHaveBeenCalledOnce()
    expect(wrapper.find('.dialog').exists()).toBe(false)
  })

  it('keeps asking and refreshes the Terms when the acceptance is refused', async () => {
    mocks.acceptTerms.mockRejectedValue({
      response: { data: { detail: 'The Terms of Service have changed.' } },
    })
    const wrapper = mountDialog()

    await findButton(wrapper, 'Accept and continue').trigger('click')
    await flushPromises()

    expect(wrapper.get('.message').text()).toBe('The Terms of Service have changed.')
    expect(mocks.reloadTerms).toHaveBeenCalledOnce()
    expect(mocks.loadUser).not.toHaveBeenCalled()
    expect(wrapper.find('.dialog').exists()).toBe(true)
  })

  it('lets the user log out instead of accepting', async () => {
    const wrapper = mountDialog()

    await findButton(wrapper, 'Log out').trigger('click')

    expect(mocks.logout).toHaveBeenCalledOnce()
    expect(mocks.acceptTerms).not.toHaveBeenCalled()
  })
})
