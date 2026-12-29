import { mount } from '@vue/test-utils'
import { expect, it, vi } from 'vitest'
import OrganizationCreator from './OrganizationCreator.vue'
import OrganizationInfo from './OrganizationInfo.vue'

const store = vi.hoisted(() => ({
  currentOrganization: { id: 'org', name: 'Original', logo: 'https://example.com/logo.png' },
  createOrganization: vi.fn(),
  updateOrganization: vi.fn(),
}))
vi.mock('@/stores/organization', () => ({ useOrganizationStore: () => store }))
vi.mock('@luml/lui', async (original) => ({
  ...(await original<typeof import('@luml/lui')>()),
  useToast: () => ({ add: vi.fn() }),
}))

it.each([OrganizationCreator, OrganizationInfo])(
  'does not overwrite organization logos when saving names',
  async (component) => {
    const wrapper = mount(component, {
      global: { stubs: { UiDialogRight: { template: '<div><slot /></div>' }, UiId: true } },
    })
    if (component === OrganizationInfo) {
      await wrapper.get('.edit-button').trigger('click')
      expect(wrapper.get<HTMLInputElement>('input').element.value).toBe('Original')
    }
    await wrapper.get('input').setValue('ab')
    await wrapper.get('form').trigger('submit')
    await vi.waitFor(() => expect(wrapper.get('input').attributes('aria-invalid')).toBe('true'))
    expect(store.createOrganization).not.toHaveBeenCalled()
    expect(store.updateOrganization).not.toHaveBeenCalled()
    await wrapper.get('input').setValue('Renamed')
    await wrapper.get('form').trigger('submit')
    await vi.waitFor(() => {
      if (component === OrganizationCreator)
        expect(store.createOrganization).toHaveBeenCalledExactlyOnceWith({ name: 'Renamed' })
      else
        expect(store.updateOrganization).toHaveBeenCalledExactlyOnceWith('org', {
          name: 'Renamed',
          logo: 'https://example.com/logo.png',
        })
    })
    wrapper.unmount()
  },
)
