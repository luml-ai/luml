import { enableAutoUnmount, flushPromises, mount } from '@vue/test-utils'
import { afterEach, beforeEach, describe, expect, it, vi } from 'vitest'
import { reactive } from 'vue'
import { LuiDialog, LuiServices, LuiToast } from '@luml/lui'
import SatellitesApiKeyModal from './SatellitesApiKeyModal.vue'

const { regenerateApiKey, addToast } = vi.hoisted(() => ({
  regenerateApiKey: vi.fn(),
  addToast: vi.fn(),
}))

const orbitStore = reactive({ getCurrentOrbitPermissions: { satellite: ['update'] as string[] } })
vi.mock('@/stores/organization', () => ({ useOrganizationStore: () => ({ readOnlyReason: null }) }))
vi.mock('@/stores/orbits', () => ({ useOrbitsStore: () => orbitStore }))

vi.mock('@/stores/satellites', () => ({
  useSatellitesStore: () => ({ regenerateApiKey }),
}))

vi.mock('vue-router', () => ({
  useRoute: () => ({ params: { organizationId: 'organization-1', id: 'orbit-1' } }),
}))

vi.mock('@luml/lui', async (importOriginal) => ({
  ...(await importOriginal<typeof import('@luml/lui')>()),
  useToast: () => ({ add: addToast }),
}))

enableAutoUnmount(afterEach)

const firstKey = 'dfssat_first-test-key-0123456789'
const secondKey = 'dfssat_second-test-key-9876543210'

function mountModal(apiKey: string | null = null) {
  return mount(SatellitesApiKeyModal, {
    props: { apiKey, satelliteId: 'satellite-1', visible: true },
    global: {
      plugins: [LuiServices],
      stubs: {
        LuiDialog: {
          components: { LuiToast },
          props: ['header'],
          template: '<div><slot /><slot name="footer" /><LuiToast /></div>',
        },
      },
    },
  })
}

describe('SatellitesApiKeyModal', () => {
  beforeEach(() => {
    orbitStore.getCurrentOrbitPermissions = { satellite: ['update'] }
    addToast.mockReset()
    regenerateApiKey.mockReset().mockResolvedValue({ key: 'test-satellite-key' })
    vi.stubGlobal('navigator', { clipboard: { writeText: vi.fn().mockResolvedValue(undefined) } })
  })

  afterEach(() => {
    vi.unstubAllGlobals()
  })

  it('reports a denied clipboard write without success feedback', async () => {
    vi.mocked(navigator.clipboard.writeText).mockRejectedValueOnce(
      new DOMException('Denied', 'NotAllowedError'),
    )
    const wrapper = mountModal('test-initial-key')
    await wrapper.get('button').trigger('click')
    await flushPromises()

    expect(wrapper.find('[aria-label="Copied"]').exists()).toBe(false)
    expect(document.querySelector('[data-severity="error"]')?.textContent).toContain(
      'Failed to copy to clipboard',
    )
    expect(addToast).not.toHaveBeenCalledWith(expect.objectContaining({ severity: 'success' }))
  })

  it('uses the existing satellite header and correct API key placeholder', () => {
    const wrapper = mountModal()

    expect(wrapper.getComponent(LuiDialog).props('header')).toBe('Satellite API key')
    expect(wrapper.get('input').attributes('placeholder')).toBe('API key')
  })

  it('preserves the connection header and supplied key for a newly created satellite', async () => {
    const wrapper = mountModal('test-initial-key')

    expect(wrapper.getComponent(LuiDialog).props('header')).toBe('Connect a new satellite')
    expect(wrapper.get('input').element.value).toBe('test-initial-key')
    await wrapper.get('button').trigger('click')
    expect(navigator.clipboard.writeText).toHaveBeenCalledWith('test-initial-key')
  })

  it('discards a regenerated key and copy feedback when closed and reopened', async () => {
    const wrapper = mountModal()
    await wrapper.get('button').trigger('click')
    await flushPromises()
    await wrapper.get('button').trigger('click')
    expect(navigator.clipboard.writeText).toHaveBeenCalledWith('test-satellite-key')

    await wrapper.setProps({ visible: false })
    await wrapper.setProps({ visible: true })

    expect(wrapper.get('input').attributes('disabled')).toBeDefined()
    expect(wrapper.get('input').element.value).not.toContain('test-satellite-key')
    expect(wrapper.text()).toContain('For security reasons, this key is no longer visible.')
    expect(wrapper.get('button').text()).toBe('Regenerate key')
    expect(wrapper.find('[aria-label="Copied"]').exists()).toBe(false)
    expect(navigator.clipboard.writeText).toHaveBeenCalledTimes(1)
  })

  it('discards a key returned after close and reopen', async () => {
    let resolveKey!: (value: { key: string }) => void
    regenerateApiKey.mockReturnValueOnce(
      new Promise((resolve) => {
        resolveKey = resolve
      }),
    )
    const wrapper = mountModal()
    await wrapper.get('button').trigger('click')
    await wrapper.setProps({ visible: false })
    await wrapper.setProps({ visible: true })

    resolveKey({ key: 'outdated-test-key' })
    await flushPromises()

    expect(wrapper.get('input').attributes('disabled')).toBeDefined()
    expect(wrapper.text()).toContain('For security reasons, this key is no longer visible.')
    expect(addToast).not.toHaveBeenCalled()
    expect(navigator.clipboard.writeText).not.toHaveBeenCalled()
  })

  it('allows retry after regeneration fails', async () => {
    regenerateApiKey.mockRejectedValueOnce(new Error('Failed'))
    const wrapper = mountModal()
    await wrapper.get('button').trigger('click')
    await flushPromises()

    expect(addToast).toHaveBeenCalledWith(expect.objectContaining({ severity: 'error' }))
    expect(wrapper.get('input').attributes('disabled')).toBeDefined()
    await wrapper.get('button').trigger('click')
    await flushPromises()
    expect(wrapper.get('input').element.value).toBe('test-satellite-key')
  })

  it('shows the current satellite prefix when the full key is unavailable', () => {
    const wrapper = mountModal()

    expect(wrapper.get('input').element.value).toBe(
      'dfssat_***************************************',
    )
    expect(wrapper.get('input').attributes('disabled')).toBeDefined()
    expect(wrapper.get('button').text()).toBe('Regenerate key')
  })

  it('keeps regeneration available after a key is generated', async () => {
    regenerateApiKey.mockResolvedValueOnce({ key: firstKey })
    const wrapper = mountModal()
    await wrapper.get('button[aria-label="Regenerate key"]').trigger('click')
    await flushPromises()

    expect(wrapper.get('input').element.value).toBe('dfssat_fir*******************0123456789')
    await wrapper.findAll('button')[0].trigger('click')
    expect(navigator.clipboard.writeText).toHaveBeenLastCalledWith(firstKey)

    regenerateApiKey.mockResolvedValueOnce({ key: secondKey })
    await wrapper.get('button[aria-label="Regenerate key"]').trigger('click')
    await flushPromises()

    expect(regenerateApiKey).toHaveBeenCalledTimes(2)
    expect(wrapper.get('input').element.value).toBe('dfssat_sec*******************9876543210')
    await wrapper.findAll('button')[0].trigger('click')
    expect(navigator.clipboard.writeText).toHaveBeenLastCalledWith(secondKey)
    expect(wrapper.find('button[aria-label="Regenerate key"]').exists()).toBe(true)
  })

  it('allows regenerating a key supplied after satellite creation', async () => {
    const wrapper = mountModal(firstKey)
    regenerateApiKey.mockResolvedValueOnce({ key: secondKey })
    await wrapper.get('button[aria-label="Regenerate key"]').trigger('click')
    await flushPromises()

    expect(wrapper.get('input').element.value).toBe('dfssat_sec*******************9876543210')
  })

  it('disables regeneration while pending and preserves the previous key after failure', async () => {
    const wrapper = mountModal(firstKey)
    let rejectRegeneration!: (error: Error) => void
    regenerateApiKey.mockReturnValueOnce(
      new Promise((_, reject) => {
        rejectRegeneration = reject
      }),
    )
    const button = wrapper.get('button[aria-label="Regenerate key"]')
    await button.trigger('click')

    expect(button.attributes('disabled')).toBeDefined()
    rejectRegeneration(new Error('Regeneration failed'))
    await flushPromises()

    expect(wrapper.get('input').element.value).toBe('dfssat_fir*******************0123456789')
    expect(button.attributes('disabled')).toBeUndefined()
    expect(addToast).toHaveBeenCalledWith(
      expect.objectContaining({ severity: 'error', detail: 'Failed to generate API Key' }),
    )
  })

  it('allows a creator to copy the new key without granting key regeneration', async () => {
    orbitStore.getCurrentOrbitPermissions = { satellite: ['create'] }
    const wrapper = mountModal('test-initial-key')
    expect(wrapper.text()).not.toContain('Regenerate key')
    await wrapper.get('button').trigger('click')
    expect(navigator.clipboard.writeText).toHaveBeenCalledWith('test-initial-key')
    expect(regenerateApiKey).not.toHaveBeenCalled()
    orbitStore.getCurrentOrbitPermissions = { satellite: ['update'] }
    await flushPromises()
    expect(wrapper.text()).toContain('Regenerate key')
    wrapper.unmount()
  })
})
