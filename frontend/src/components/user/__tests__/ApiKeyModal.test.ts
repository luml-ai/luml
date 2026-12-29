import { LuiConfirmDialog, LuiServices, LuiToast } from '@luml/lui'
import { enableAutoUnmount, flushPromises, mount } from '@vue/test-utils'
import { afterEach, beforeEach, describe, expect, it, vi } from 'vitest'
import ApiKeyModal from '../ApiKeyModal.vue'

const store = vi.hoisted(() => ({
  isUserApiKeyExist: true,
  createApiKey: vi.fn(),
  deleteApiKey: vi.fn(),
}))
vi.mock('@/stores/user', () => ({ useUserStore: () => store }))

const writeText = vi.fn()

enableAutoUnmount(afterEach)

describe('API key dialog', () => {
  beforeEach(async () => {
    vi.stubGlobal('navigator', { clipboard: { writeText } })
    store.createApiKey.mockResolvedValue('new-key')
    mount(
      {
        components: { ApiKeyModal, LuiConfirmDialog, LuiToast },
        template: '<ApiKeyModal show /><LuiConfirmDialog /><LuiToast />',
      },
      { global: { plugins: [LuiServices] } },
    )
    await flushPromises()
  })
  afterEach(() => {
    vi.unstubAllGlobals()
  })

  async function click(label: string): Promise<void> {
    const button = Array.from(document.querySelectorAll('button')).find(
      (button) => button.textContent === label || button.getAttribute('aria-label') === label,
    )
    if (!button) throw new Error(`Missing button: ${label}`)
    button.click()
    await flushPromises()
  }

  it('only offers to copy a newly generated key', async () => {
    expect(document.querySelector('[aria-label="Copy API key"]')).toBeNull()
    await click('Regenerate key')
    await click('Copy API key')
    expect(writeText).toHaveBeenCalledExactlyOnceWith('new-key')
    expect(document.body.textContent).toContain('API key copied to clipboard.')
  })

  it('reports a clipboard failure without claiming success', async () => {
    writeText.mockRejectedValueOnce(new Error('Clipboard unavailable'))
    await click('Regenerate key')
    await click('Copy API key')
    expect(document.body.textContent).toContain('Failed to copy to clipboard')
    expect(document.body.textContent).not.toContain('API key copied to clipboard.')
  })

  it('requires confirmation before deleting the key', async () => {
    await click('Delete API key')
    expect(document.querySelectorAll('[role=alertdialog]')).toHaveLength(1)
    expect(store.deleteApiKey).not.toHaveBeenCalled()
    await click('Delete')
    expect(store.deleteApiKey).toHaveBeenCalledOnce()
  })
})
