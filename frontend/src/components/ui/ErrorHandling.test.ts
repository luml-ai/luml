import { h, type Component } from 'vue'
import { enableAutoUnmount, flushPromises, mount } from '@vue/test-utils'
import { afterEach, beforeEach, describe, expect, it, vi } from 'vitest'
import UiCopyButton from './UiCopyButton.vue'
import { LuiServices, LuiToast, LuiValueView } from '@luml/lui'
import DeploymentErrorModal from '../deployments/error/DeploymentErrorModal.vue'
import UploadData from './UploadData.vue'

const mocks = vi.hoisted(() => ({ toast: vi.fn() }))
vi.mock('@luml/lui', async (importOriginal) => ({
  ...(await importOriginal<typeof import('@luml/lui')>()),
  useToast: () => ({ add: mocks.toast }),
}))

enableAutoUnmount(afterEach)
const copiedIcon = '.lucide-copy-check, .lucide-check'
const global = {
  plugins: [LuiServices],
  stubs: {
    LuiDialog: { template: '<div><slot /><slot name="footer" /></div>' },
    FileInput: true,
  },
  directives: { tooltip: () => {} },
}

beforeEach(() => {
  vi.clearAllMocks()
})
afterEach(() => vi.unstubAllGlobals())

describe('clipboard feedback', () => {
  it.each([
    ['copy button', UiCopyButton, { text: 'text' }],
    ['multi type text', LuiValueView, { text: { value: 'text' }, title: 'Result' }],
    [
      'deployment error',
      DeploymentErrorModal,
      { error: 'Failure', reason: 'Error', visible: true },
    ],
  ] as const)(
    'reports rejected writes in %s without showing copied feedback',
    async (_, component, props) => {
      vi.stubGlobal('navigator', {
        clipboard: {
          writeText: vi.fn().mockRejectedValue(new DOMException('Denied', 'NotAllowedError')),
        },
      })
      const wrapper = mount(
        { render: () => h('div', [h(LuiToast), h(component as Component, props)]) },
        {
          global,
        },
      )
      const copyButton = wrapper.find('[aria-label="Copy"]')
      await (copyButton.exists() ? copyButton : wrapper.get('button')).trigger('click')
      await flushPromises()
      expect(wrapper.find(copiedIcon).exists()).toBe(false)
      if (component === DeploymentErrorModal) {
        expect(mocks.toast).toHaveBeenCalledWith(
          expect.objectContaining({ severity: 'error', detail: 'Failed to copy to clipboard' }),
        )
      } else {
        expect(document.querySelector('.lui-toast[data-severity="error"]')?.textContent).toContain(
          'Failed to copy to clipboard',
        )
      }
    },
  )

  it('shows copied feedback only after the clipboard write succeeds', async () => {
    let finish!: () => void
    vi.stubGlobal('navigator', {
      clipboard: {
        writeText: vi.fn().mockReturnValue(
          new Promise<void>((resolve) => {
            finish = resolve
          }),
        ),
      },
    })
    const wrapper = mount(UiCopyButton, { props: { text: 'text' }, global })
    await wrapper.get('button').trigger('click')
    expect(wrapper.find(copiedIcon).exists()).toBe(false)
    finish()
    await flushPromises()
    expect(wrapper.find(copiedIcon).exists()).toBe(true)
  })
})

describe('sample dataset loading', () => {
  const props = {
    isTableExist: false,
    errors: { size: false, columns: false, rows: false },
    file: {},
    minColumnsCount: 2,
    minRowsCount: 2,
    resources: [],
    sampleFileName: 'sample.csv',
  }
  it.each([404, 403, 500])('does not emit a %s response body as CSV', async (status) => {
    const text = vi.fn().mockResolvedValue('<html>Error</html>')
    vi.stubGlobal('fetch', vi.fn().mockResolvedValue({ ok: false, status, text }))
    const wrapper = mount(UploadData, { props, global })
    await wrapper.get('button').trigger('click')
    await flushPromises()
    expect(wrapper.emitted('selectFile')).toBeUndefined()
    expect(text).not.toHaveBeenCalled()
    expect(mocks.toast).toHaveBeenCalledWith(
      expect.objectContaining({ severity: 'error', detail: 'Failed to load sample dataset' }),
    )
  })
  it('emits a successfully fetched CSV', async () => {
    vi.stubGlobal('fetch', vi.fn().mockResolvedValue({ ok: true, text: async () => 'a,b\n1,2' }))
    const wrapper = mount(UploadData, { props, global })
    await wrapper.get('button').trigger('click')
    await flushPromises()
    expect(wrapper.emitted('selectFile')?.[0]?.[0]).toMatchObject({
      name: 'sample.csv',
      type: 'text/csv',
    })
    expect(mocks.toast).not.toHaveBeenCalled()
  })
  it('reports network failures', async () => {
    vi.stubGlobal('fetch', vi.fn().mockRejectedValue(new TypeError('Network failed')))
    const wrapper = mount(UploadData, { props, global })
    await wrapper.get('button').trigger('click')
    await flushPromises()
    expect(wrapper.emitted('selectFile')).toBeUndefined()
    expect(mocks.toast).toHaveBeenCalledWith(expect.objectContaining({ severity: 'error' }))
  })
})
