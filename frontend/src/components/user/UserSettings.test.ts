import { mount } from '@vue/test-utils'
import { createPinia, defineStore } from 'pinia'
import { computed } from 'vue'
import { afterEach, describe, expect, it, vi } from 'vitest'
import { LuiServices } from '@luml/lui'
import UserSettings from './UserSettings.vue'

const state = vi.hoisted(() => ({ sso: false, updateUser: vi.fn() }))
vi.mock('@/stores/user', () => ({ useUserStore: () => useTestUser() }))
const useTestUser = defineStore('settings-test', () => ({
  getUserFullName: computed(() => 'Original Name'),
  getUserEmail: computed(() => 'old@example.com'),
  getUserAvatar: computed(() => null),
  isUserLoggedWithSSO: computed(() => state.sso),
  isUserDisabled: computed(() => false),
  updateUser: state.updateUser,
}))
function mountSettings() {
  return mount(UserSettings, {
    global: {
      plugins: [createPinia(), LuiServices],
      stubs: { DeleteAccountModal: true },
    },
  })
}

describe('profile email', () => {
  let wrapper: ReturnType<typeof mountSettings> | undefined
  afterEach(() => {
    wrapper?.unmount()
    state.updateUser.mockReset()
    state.sso = false
    vi.useRealTimers()
  })

  it.each([
    ['Change email', 'input[name=email]', 'showChangeEmail'],
    ['Change password', 'input[name=password]', 'showChangePassword'],
  ] as const)(
    'opens %s from the pencil in a read-only field without submitting the profile',
    async (label, field, event) => {
      wrapper = mountSettings()
      expect(wrapper.get(field).attributes('readonly')).toBeDefined()
      const change = wrapper.get(`button[aria-label="${label}"]`)
      expect(change.attributes('type')).toBe('button')
      await change.trigger('click')
      expect(wrapper.emitted(event)).toHaveLength(1)
      expect(state.updateUser).not.toHaveBeenCalled()
    },
  )

  it('shows the password masked, never as a password input', () => {
    wrapper = mountSettings()
    const password = wrapper.get<HTMLInputElement>('input[name=password]')
    expect(password.attributes('type')).not.toBe('password')
    expect(password.element.value).toBe('••••••••')
  })

  it('clears the name and shows its validation error on blur', async () => {
    vi.useFakeTimers()
    wrapper = mountSettings()
    const input = wrapper.get<HTMLInputElement>('input[name=username]')
    await input.trigger('focus')
    await wrapper.get('button[aria-label="Clear name"]').trigger('click')
    expect(input.element.value).toBe('')
    await vi.runAllTimersAsync()
    expect(wrapper.find('[role=alert]').exists()).toBe(false)
    await input.trigger('blur')
    await vi.runAllTimersAsync()
    expect(wrapper.get('[role=alert]').text()).toBe('Name must be more 3 characters')
    expect(state.updateUser).not.toHaveBeenCalled()
  })

  it('closes without submitting an unchanged profile', async () => {
    vi.useFakeTimers()
    wrapper = mountSettings()
    await wrapper.get('form').trigger('submit')
    await vi.runAllTimersAsync()
    expect(wrapper.emitted('close')).toHaveLength(1)
    expect(state.updateUser).not.toHaveBeenCalled()
  })

  it('submits only the changed full name', async () => {
    vi.useFakeTimers()
    state.updateUser.mockResolvedValueOnce({ detail: 'Updated' })
    wrapper = mountSettings()
    await wrapper.get('input[name="username"]').setValue('Updated Name')
    await wrapper.get('form').trigger('submit')
    await vi.runAllTimersAsync()
    expect(state.updateUser).toHaveBeenCalledExactlyOnceWith({ full_name: 'Updated Name' })
  })

  it('shows a provider hint with no change action for SSO accounts', () => {
    state.sso = true
    wrapper = mountSettings()
    expect(wrapper.text()).toContain('Email is managed by your sign-in provider.')
    expect(wrapper.find('button[aria-label="Change email"]').exists()).toBe(false)
    expect(wrapper.find('button[aria-label="Change password"]').exists()).toBe(false)
    expect(wrapper.find('input[name=password]').exists()).toBe(false)
    expect(wrapper.get('input[name=email]').attributes('readonly')).toBeDefined()
  })
})
