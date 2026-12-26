import { flushPromises, mount } from '@vue/test-utils'
import { afterEach, beforeEach, describe, expect, it, vi } from 'vitest'
import { reactive } from 'vue'
import type { ITerms } from '@/lib/api/api.interfaces'
import type { TTermsLoadStatus } from '@/stores/terms'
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
  push: vi.fn(),
}))
const authStore = reactive({ isAuth: true, logout: mocks.logout })
const userStore = reactive({
  isUserLoaded: true,
  isUserLoadFailed: false,
  isTermsAcceptanceRequired: false,
  loadUser: mocks.loadUser,
})
const termsStore = reactive({
  terms: null as ITerms | null,
  status: 'loaded' as TTermsLoadStatus,
  loadTerms: mocks.loadTerms,
  reloadTerms: mocks.reloadTerms,
})
const route = reactive({ meta: {} as { layout?: string; requireAuth?: boolean } })

vi.mock('@/lib/api', () => ({ api: { acceptTerms: mocks.acceptTerms } }))
vi.mock('@/stores/auth', () => ({ useAuthStore: () => authStore }))
vi.mock('@/stores/user', () => ({ useUserStore: () => userStore }))
vi.mock('@/stores/terms', () => ({ useTermsStore: () => termsStore }))
vi.mock('vue-router', () => ({
  useRoute: () => route,
  useRouter: () => ({ push: mocks.push }),
}))

const mounted: ReturnType<typeof mount>[] = []

const mountDialog = () => {
  const wrapper = mount(TermsAcceptanceDialog, {
    slots: { default: '<main class="application" />' },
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

type Dialog = ReturnType<typeof mountDialog>

const findButton = (wrapper: Dialog, label: string) => {
  const button = wrapper.findAll('button').find((item) => item.text() === label)
  if (!button) throw new Error(`Button "${label}" not found`)
  return button
}

const shown = (wrapper: Dialog) => ({
  application: wrapper.find('.application').exists(),
  dialog: wrapper.find('.dialog').exists(),
})

const buttons = (wrapper: Dialog) => wrapper.findAll('button').map((button) => button.text())

describe('TermsAcceptanceDialog', () => {
  beforeEach(() => {
    vi.resetAllMocks()
    authStore.isAuth = true
    userStore.isUserLoaded = true
    userStore.isUserLoadFailed = false
    userStore.isTermsAcceptanceRequired = true
    termsStore.terms = TERMS
    termsStore.status = 'loaded'
    route.meta = {}
  })

  afterEach(() => {
    mounted.splice(0).forEach((wrapper) => wrapper.unmount())
  })

  it('shows the application to a visitor who is not signed in', () => {
    authStore.isAuth = false
    userStore.isUserLoaded = false
    userStore.isUserLoadFailed = true
    termsStore.terms = null
    termsStore.status = 'idle'
    const wrapper = mountDialog()

    expect(shown(wrapper)).toEqual({ application: true, dialog: false })
    expect(mocks.loadTerms).not.toHaveBeenCalled()
  })

  it('shows the application to a user who has accepted the current Terms', () => {
    userStore.isTermsAcceptanceRequired = false
    termsStore.terms = null
    termsStore.status = 'idle'
    const wrapper = mountDialog()

    expect(shown(wrapper)).toEqual({ application: true, dialog: false })
    expect(mocks.loadTerms).not.toHaveBeenCalled()
  })

  it('shows neither the application nor the prompt while the Terms are loading', async () => {
    termsStore.terms = null
    termsStore.status = 'loading'
    const wrapper = mountDialog()

    expect(shown(wrapper)).toEqual({ application: false, dialog: false })
    expect(mocks.loadTerms).toHaveBeenCalledOnce()

    termsStore.terms = TERMS
    termsStore.status = 'loaded'
    await flushPromises()

    expect(shown(wrapper)).toEqual({ application: false, dialog: true })
    expect(buttons(wrapper)).toEqual(['Log out', 'Accept and continue'])
  })

  it('links the documents, hides the application and cannot be dismissed', () => {
    const wrapper = mountDialog()

    expect(shown(wrapper)).toEqual({ application: false, dialog: true })
    expect(wrapper.findAll('a').map((link) => link.attributes('href'))).toEqual([
      TERMS.terms_url,
      TERMS.privacy_policy_url,
    ])
    expect(buttons(wrapper)).toEqual(['Log out', 'Accept and continue'])
    expect(wrapper.findComponent({ name: 'Dialog' }).props()).toMatchObject({
      closable: false,
      closeOnEscape: false,
    })
  })

  it('records the acceptance of the version shown and opens the application', async () => {
    mocks.acceptTerms.mockResolvedValue(undefined)
    mocks.loadUser.mockImplementation(async () => {
      userStore.isTermsAcceptanceRequired = false
    })
    const wrapper = mountDialog()

    await findButton(wrapper, 'Accept and continue').trigger('click')
    await flushPromises()

    expect(mocks.acceptTerms).toHaveBeenCalledExactlyOnceWith(TERMS.version)
    expect(mocks.loadUser).toHaveBeenCalledOnce()
    expect(shown(wrapper)).toEqual({ application: true, dialog: false })
  })

  it('keeps asking and refreshes the Terms when the acceptance is refused', async () => {
    mocks.acceptTerms.mockRejectedValue({
      response: { data: { detail: 'The Terms of Service have changed.' } },
    })
    let finishReload = () => {}
    mocks.reloadTerms.mockImplementation(() => {
      termsStore.status = 'loading'
      return new Promise<void>((resolve) => {
        finishReload = () => {
          termsStore.status = 'loaded'
          resolve()
        }
      })
    })
    const wrapper = mountDialog()

    await findButton(wrapper, 'Accept and continue').trigger('click')
    await flushPromises()

    expect(mocks.reloadTerms).toHaveBeenCalledOnce()
    expect(shown(wrapper)).toEqual({ application: false, dialog: true })

    finishReload()
    await flushPromises()

    expect(wrapper.get('.message').text()).toBe('The Terms of Service have changed.')
    expect(mocks.loadUser).not.toHaveBeenCalled()
    expect(shown(wrapper)).toEqual({ application: false, dialog: true })
    expect(buttons(wrapper)).toEqual(['Log out', 'Accept and continue'])
  })

  it('shows no error of an earlier attempt when the prompt opens for the next session', async () => {
    mocks.acceptTerms.mockRejectedValue({
      response: { data: { detail: 'The Terms of Service have changed.' } },
    })
    const wrapper = mountDialog()
    await findButton(wrapper, 'Accept and continue').trigger('click')
    await flushPromises()
    expect(wrapper.get('.message').text()).toBe('The Terms of Service have changed.')

    authStore.isAuth = false
    await flushPromises()
    expect(shown(wrapper)).toEqual({ application: true, dialog: false })
    authStore.isAuth = true
    await flushPromises()

    expect(shown(wrapper)).toEqual({ application: false, dialog: true })
    expect(wrapper.find('.message').exists()).toBe(false)
  })

  it('lets the user log out instead of accepting', async () => {
    const wrapper = mountDialog()

    await findButton(wrapper, 'Log out').trigger('click')

    expect(mocks.logout).toHaveBeenCalledOnce()
    expect(mocks.acceptTerms).not.toHaveBeenCalled()
    expect(mocks.push).not.toHaveBeenCalled()
  })

  it('leaves a page that needs a session before it logs out', async () => {
    route.meta = { requireAuth: true }
    let finishNavigation = () => {}
    mocks.push.mockReturnValue(
      new Promise<void>((resolve) => {
        finishNavigation = resolve
      }),
    )
    const wrapper = mountDialog()

    await findButton(wrapper, 'Log out').trigger('click')
    await flushPromises()

    expect(mocks.push).toHaveBeenCalledExactlyOnceWith({ name: 'home' })
    expect(mocks.logout).not.toHaveBeenCalled()

    finishNavigation()
    await flushPromises()

    expect(mocks.logout).toHaveBeenCalledOnce()
  })

  it('logs out even when the page that needs a session cannot be left', async () => {
    route.meta = { requireAuth: true }
    mocks.push.mockRejectedValue(new Error('Navigation failed'))
    const wrapper = mountDialog()

    await findButton(wrapper, 'Log out').trigger('click')
    await flushPromises()

    expect(mocks.logout).toHaveBeenCalledOnce()
  })

  it.each<{ name: string; status: TTermsLoadStatus }>([
    { name: 'cannot be loaded', status: 'failed' },
    { name: 'are no longer set up', status: 'loaded' },
  ])('offers to retry or log out when the Terms $name', async ({ status }) => {
    termsStore.terms = null
    termsStore.status = status
    mocks.reloadTerms.mockImplementation(async () => {
      termsStore.terms = TERMS
      termsStore.status = 'loaded'
    })
    const wrapper = mountDialog()

    expect(shown(wrapper)).toEqual({ application: false, dialog: true })
    expect(wrapper.get('.dialog').text()).toContain(
      'We could not check whether you have accepted the Terms of Service.',
    )
    expect(buttons(wrapper)).toEqual(['Log out', 'Retry'])
    expect(wrapper.findAll('a')).toHaveLength(0)

    await findButton(wrapper, 'Retry').trigger('click')
    await flushPromises()

    expect(mocks.loadUser).toHaveBeenCalledOnce()
    expect(mocks.reloadTerms).toHaveBeenCalledOnce()
    expect(shown(wrapper)).toEqual({ application: false, dialog: true })
    expect(buttons(wrapper)).toEqual(['Log out', 'Accept and continue'])
  })

  it.each<{ name: string; status: TTermsLoadStatus; terms: ITerms | null }>([
    { name: 'the Terms are set up', status: 'loaded', terms: TERMS },
    { name: 'the Terms cannot be loaded either', status: 'failed', terms: null },
  ])(
    'offers to retry or log out when the profile cannot be loaded and $name',
    async ({ status, terms }) => {
      userStore.isUserLoaded = false
      userStore.isUserLoadFailed = true
      userStore.isTermsAcceptanceRequired = false
      termsStore.terms = terms
      termsStore.status = status
      mocks.loadUser.mockImplementation(async () => {
        userStore.isUserLoaded = true
        userStore.isUserLoadFailed = false
      })
      const wrapper = mountDialog()

      expect(shown(wrapper)).toEqual({ application: false, dialog: true })
      expect(buttons(wrapper)).toEqual(['Log out', 'Retry'])

      await findButton(wrapper, 'Retry').trigger('click')
      await flushPromises()

      expect(mocks.loadUser).toHaveBeenCalledOnce()
      expect(mocks.reloadTerms).toHaveBeenCalledOnce()
      expect(shown(wrapper)).toEqual({ application: true, dialog: false })
    },
  )

  it('keeps the error when the retry fails as well', async () => {
    userStore.isUserLoaded = false
    userStore.isUserLoadFailed = true
    mocks.loadUser.mockRejectedValue(new Error('Network unavailable'))
    const wrapper = mountDialog()

    await findButton(wrapper, 'Retry').trigger('click')
    await flushPromises()

    expect(shown(wrapper)).toEqual({ application: false, dialog: true })
    expect(buttons(wrapper)).toEqual(['Log out', 'Retry'])
  })

  it('lets the user log out when the acceptance cannot be checked', async () => {
    userStore.isUserLoaded = false
    userStore.isUserLoadFailed = true
    const wrapper = mountDialog()

    await findButton(wrapper, 'Log out').trigger('click')

    expect(mocks.logout).toHaveBeenCalledOnce()
    expect(mocks.loadUser).not.toHaveBeenCalled()
  })

  it('shows nothing while the profile of a signed-in user is still loading', () => {
    userStore.isUserLoaded = false
    userStore.isTermsAcceptanceRequired = false
    const wrapper = mountDialog()

    expect(shown(wrapper)).toEqual({ application: false, dialog: false })
  })

  it('checks whether the Terms are set up when the profile is missing', () => {
    userStore.isUserLoaded = false
    userStore.isUserLoadFailed = true
    termsStore.terms = null
    termsStore.status = 'idle'
    const wrapper = mountDialog()

    expect(mocks.loadTerms).toHaveBeenCalledOnce()
    expect(shown(wrapper)).toEqual({ application: false, dialog: false })
  })

  it('shows the application without a profile when the Terms are not set up', () => {
    userStore.isUserLoaded = false
    userStore.isUserLoadFailed = true
    termsStore.terms = null
    const wrapper = mountDialog()

    expect(shown(wrapper)).toEqual({ application: true, dialog: false })
  })

  it('leaves the sign-in pages visible while they load the profile', () => {
    route.meta = { layout: 'clear' }
    userStore.isUserLoaded = false
    userStore.isUserLoadFailed = true
    termsStore.terms = null
    termsStore.status = 'failed'
    const wrapper = mountDialog()

    expect(shown(wrapper)).toEqual({ application: true, dialog: false })
    expect(mocks.loadTerms).not.toHaveBeenCalled()
  })

  it('asks on the sign-in pages too once the profile says acceptance is required', () => {
    route.meta = { layout: 'clear' }
    const wrapper = mountDialog()

    expect(shown(wrapper)).toEqual({ application: false, dialog: true })
    expect(buttons(wrapper)).toEqual(['Log out', 'Accept and continue'])
  })
})
