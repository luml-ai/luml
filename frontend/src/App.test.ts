import { enableAutoUnmount, shallowMount } from '@vue/test-utils'
import { afterEach, beforeEach, describe, expect, it, vi } from 'vitest'
import { nextTick, reactive } from 'vue'
import App from './App.vue'

const organizationStore = reactive({ detailsWaitMessage: null as string | null })
const orbitsStore = reactive({ detailsWaitMessage: null as string | null })
const toast = vi.hoisted(() => vi.fn())

vi.mock('@/stores/organization', () => ({ useOrganizationStore: () => organizationStore }))
vi.mock('@/stores/orbits', () => ({ useOrbitsStore: () => orbitsStore }))
vi.mock('@/stores/theme', () => ({ useThemeStore: () => ({ checkTheme: vi.fn() }) }))
vi.mock('@/hooks/useAppScrollbarFix', () => ({ useAppScrollbarFix: vi.fn() }))
vi.mock('primevue', async (importOriginal) => ({
  ...(await importOriginal<typeof import('primevue')>()),
  useToast: () => ({ add: toast }),
}))

enableAutoUnmount(afterEach)

function mountApp() {
  return shallowMount(App, { global: { stubs: { 'd-confirm-dialog': true } } })
}

describe('App permission loads refused with 429', () => {
  beforeEach(() => {
    organizationStore.detailsWaitMessage = null
    orbitsStore.detailsWaitMessage = null
  })

  it.each([
    ['organization', organizationStore],
    ['orbit', orbitsStore],
  ])('shows the wait once for each refused load of the %s details', async (_, store) => {
    mountApp()

    store.detailsWaitMessage = 'Too many requests. Try again in 30 seconds.'
    await nextTick()

    expect(toast).toHaveBeenCalledExactlyOnceWith(
      expect.objectContaining({
        severity: 'error',
        detail: 'Too many requests. Try again in 30 seconds.',
      }),
    )

    store.detailsWaitMessage = null
    await nextTick()
    expect(toast).toHaveBeenCalledOnce()

    store.detailsWaitMessage = 'Too many requests. Try again in 30 seconds.'
    await nextTick()
    expect(toast).toHaveBeenCalledTimes(2)
  })

  it('shows nothing while no load is refused', async () => {
    mountApp()
    await nextTick()

    expect(toast).not.toHaveBeenCalled()
  })
})
