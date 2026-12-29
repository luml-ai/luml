import { afterEach, assert, beforeEach, describe, expect, it, vi } from 'vitest'
import { flushPromises, mount, type VueWrapper } from '@vue/test-utils'
import { createPinia, setActivePinia } from 'pinia'
import { AxiosError, type InternalAxiosRequestConfig } from 'axios'
import { Window } from '@/api/monitoring/interfaces'

const failures = vi.hoisted(() => ({ unauthorized: false }))

vi.mock('@/api/api.mock', async (importOriginal) => {
  const original = await importOriginal<typeof import('@/api/api.mock')>()
  return {
    ...original,
    mockAdapter: async (config: InternalAxiosRequestConfig) => {
      if (failures.unauthorized) {
        throw new AxiosError('Unauthorized', AxiosError.ERR_BAD_REQUEST, config, null, {
          data: { detail: 'session expired' },
          status: 401,
          statusText: 'Unauthorized',
          headers: {},
          config,
        })
      }
      return original.mockAdapter(config)
    },
  }
})

vi.stubEnv('VITE_API_MOCK', 'true')

const WAIT = { timeout: 4000, interval: 25 }

const bodyText = () => document.body.textContent ?? ''

const waitForText = (text: string) => vi.waitFor(() => expect(bodyText()).toContain(text), WAIT)

const findButton = (text: string, scope: ParentNode = document.body) =>
  Array.from(scope.querySelectorAll<HTMLElement>('button, [role="tab"]')).find(
    (element) => element.textContent?.trim() === text,
  )

const click = async (text: string, scope: ParentNode = document.body): Promise<void> => {
  const element = await vi.waitFor(() => {
    const found = findButton(text, scope)
    expect(found, `button "${text}"`).toBeTruthy()
    return found as HTMLElement
  }, WAIT)
  element.dispatchEvent(new MouseEvent('mousedown', { bubbles: true }))
  element.click()
  await flushPromises()
}

describe('monitoring dashboard', () => {
  let wrapper: VueWrapper | null = null

  const mountApp = async () => {
    const { default: App } = await import('./App.vue')
    const { LuiServices, vTooltip } = await import('@luml/lui')
    const pinia = createPinia()
    setActivePinia(pinia)
    wrapper = mount(App, {
      attachTo: document.body,
      global: {
        plugins: [pinia, LuiServices],
        directives: { tooltip: vTooltip },
        stubs: { MApexChart: true, transition: false },
      },
    })
    await flushPromises()
    return wrapper
  }

  beforeEach(async () => {
    vi.stubGlobal(
      'ResizeObserver',
      class {
        observe() {}
        unobserve() {}
        disconnect() {}
      },
    )
    failures.unauthorized = false
    localStorage.clear()
    sessionStorage.clear()
    const [{ resetMockState }, { resetSessionExpiredReport }] = await Promise.all([
      import('@/api/api.mock'),
      import('@/api/api.interceptors'),
    ])
    resetMockState()
    resetSessionExpiredReport()
  })

  afterEach(() => {
    wrapper?.unmount()
    wrapper = null
    document.body.innerHTML = ''
    vi.restoreAllMocks()
    vi.unstubAllGlobals()
  })

  it('shows the deployment and the model-specific tabs', async () => {
    await mountApp()
    await waitForText('insurance-charges-regressor')
    await vi.waitFor(() => {
      expect(findButton('Data quality')).toBeTruthy()
      expect(findButton('Feature drift')).toBeTruthy()
    }, WAIT)
  })

  it('navigates between tabs', async () => {
    await mountApp()
    await click('Runtime')
    await waitForText('Latency p50')
    await click('Traces')
    await waitForText('evt-00001')
  })

  it('reloads the active section when a filter changes', async () => {
    const { api } = await import('@/api')
    const getOverview = vi.spyOn(api.monitoring, 'getOverview')
    await mountApp()
    await vi.waitFor(() => expect(getOverview).toHaveBeenCalled(), WAIT)
    await click('30d')
    await vi.waitFor(
      () =>
        expect(getOverview).toHaveBeenLastCalledWith(
          expect.objectContaining({ window: Window.D30 }),
        ),
      WAIT,
    )
  })

  it('discards an unfinished custom comparison when the popover closes', async () => {
    await mountApp()
    await waitForText('Top drifted features')
    await click('Compare')
    await click('Previous')
    await waitForText('Compared with: previous period')
    const popover = document.querySelector('[role="dialog"]')
    assert(popover)
    await click('Custom', popover)
    await waitForText('Apply')
    const field = popover.querySelector('[role="spinbutton"]')
    assert(field)
    field.dispatchEvent(
      new KeyboardEvent('keydown', { key: 'Escape', bubbles: true, cancelable: true }),
    )
    await vi.waitFor(() => expect(popover.isConnected).toBe(false))
    await click('Compare')
    await waitForText('Select comparison mode')
    expect(findButton('Apply')).toBeUndefined()
    expect(bodyText()).toContain('Compared with: previous period')
  })

  it('pages traces and returns to the first page when sorting by latency', async () => {
    const { api } = await import('@/api')
    const requests = vi.spyOn(api.monitoring, 'getTraces')
    await mountApp()
    await click('Traces')
    await waitForText('evt-00001')
    await click('2')
    await waitForText('evt-00021')
    expect(findButton('evt-00001')).toBeUndefined()
    await click('Latency')
    await vi.waitFor(() => {
      expect(requests).toHaveBeenLastCalledWith(
        expect.anything(),
        expect.objectContaining({ offset: 0, sort: 'latency', order: 'desc' }),
      )
    }, WAIT)
    expect(findButton('Latency')?.closest('th')?.ariaSort).toBe('descending')
  })

  it('opens a trace with its spans', async () => {
    await mountApp()
    await click('Traces')
    await click('evt-00001')
    await waitForText('model.predict')
  })

  it('closes only the expanded chart on Escape', async () => {
    await mountApp()
    await click('Alerts')
    await click('Latency p95')
    await waitForText('Metric over time')
    const expand = document.querySelector<HTMLButtonElement>(
      '[role="dialog"] [aria-label="Maximize"]',
    )
    assert(expand)
    expand.click()
    await vi.waitFor(() => expect(document.querySelectorAll('[role="dialog"]')).toHaveLength(2))
    document.dispatchEvent(new KeyboardEvent('keydown', { key: 'Escape', bubbles: true }))
    await vi.waitFor(() => expect(document.querySelectorAll('[role="dialog"]')).toHaveLength(1))
    expect(findButton('Acknowledge')).toBeTruthy()
  })

  it('acknowledges an alert from its dialog', async () => {
    const { api } = await import('@/api')
    const acknowledge = vi.spyOn(api.monitoring, 'acknowledgeAlert')
    await mountApp()
    await click('Alerts')
    await vi.waitFor(() => {
      const opener = document.body.querySelector<HTMLElement>('table tbody tr button')
      expect(opener).toBeTruthy()
      opener?.click()
    }, WAIT)
    await click('Acknowledge')
    await vi.waitFor(() => expect(acknowledge).toHaveBeenCalledTimes(1), WAIT)
    await vi.waitFor(() => expect(findButton('Acknowledged')).toBeTruthy(), WAIT)
    await waitForText('Alert acknowledged')
    expect(document.querySelectorAll('[data-severity="success"]')).toHaveLength(1)
  })

  it('keeps the alert open and allows retry after an acknowledgement failure', async () => {
    const { api } = await import('@/api')
    vi.spyOn(api.monitoring, 'acknowledgeAlert').mockRejectedValueOnce(new Error('Offline'))
    await mountApp()
    await click('Alerts')
    await click('Missing rate · region')
    await click('Acknowledge')
    await waitForText('Could not acknowledge alert')
    expect(document.querySelectorAll('[data-severity="error"]')).toHaveLength(1)
    await click('Acknowledge')
    await waitForText('Alert acknowledged')
    await click('Show region in Data Quality')
    await waitForText('Checks in this window')
    expect(findButton('Data quality')?.ariaSelected).toBe('true')
    expect(document.querySelectorAll('[role="dialog"]')).toHaveLength(1)
  })

  it('replaces the dashboard with a notice when the session expires', async () => {
    failures.unauthorized = true
    await mountApp()
    await waitForText('Session expired')
  })
})
