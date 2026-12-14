import { mount } from '@vue/test-utils'
import { afterEach, beforeEach, describe, expect, it, vi } from 'vitest'
import UserChangePassword from './UserChangePassword.vue'

const changePassword = vi.hoisted(() => vi.fn())
vi.mock('@/stores/user', () => ({ useUserStore: () => ({ changePassword }) }))

describe('change password dialog', () => {
  let wrapper: ReturnType<typeof mount<typeof UserChangePassword>>

  beforeEach(() => {
    vi.useFakeTimers()
    wrapper = mount(UserChangePassword)
  })

  afterEach(() => {
    wrapper.unmount()
    vi.useRealTimers()
    changePassword.mockReset()
  })

  it('names each password input through its label', () => {
    for (const [name, autocomplete] of [
      ['current_password', 'current-password'],
      ['new_password', 'new-password'],
      ['confirmPassword', 'new-password'],
    ]) {
      const input = wrapper.get(`input[name="${name}"]`)
      expect(wrapper.get(`label[for="${input.attributes('id')}"]`).text()).not.toBe('')
      expect(input.attributes('autocomplete')).toBe(autocomplete)
    }
  })

  it('requires a matching confirmation and sends only the old and new passwords', async () => {
    await wrapper.get('input[name=current_password]').setValue('old-password')
    await wrapper.get('input[name=new_password]').setValue('new-password')
    const confirmation = wrapper.get('input[name=confirmPassword]')
    await confirmation.setValue('different-password')
    await wrapper.get('form').trigger('submit')
    await vi.runAllTimersAsync()
    expect(changePassword).not.toHaveBeenCalled()
    const error = wrapper.get('[role=alert]')
    expect(error.text()).toBe('Passwords must match')
    expect(confirmation.attributes('aria-describedby')).toBe(error.attributes('id'))

    await confirmation.setValue('new-password')
    await wrapper.get('form').trigger('submit')
    await vi.runAllTimersAsync()
    expect(changePassword).toHaveBeenCalledExactlyOnceWith({
      current_password: 'old-password',
      new_password: 'new-password',
    })
    expect(wrapper.emitted('success')).toHaveLength(1)
  })
})
