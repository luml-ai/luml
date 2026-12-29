import { mount } from '@vue/test-utils'
import { afterEach, beforeEach, describe, expect, it, vi } from 'vitest'
import UserChangeEmail from './UserChangeEmail.vue'

const { changeEmail } = vi.hoisted(() => ({ changeEmail: vi.fn() }))
vi.mock('@/lib/api', () => ({ api: { changeEmail } }))

describe('change email dialog', () => {
  let wrapper: ReturnType<typeof mount<typeof UserChangeEmail>>
  beforeEach(() => {
    changeEmail.mockReset().mockResolvedValue({
      detail: 'If this address can be used, we have sent a confirmation link to it',
    })
    vi.useFakeTimers()
    wrapper = mount(UserChangeEmail)
  })
  afterEach(() => {
    wrapper.unmount()
    vi.useRealTimers()
  })

  async function submit(email = 'new@example.com', password = 'current-password'): Promise<void> {
    await wrapper.get('input[name="new_email"]').setValue(email)
    await wrapper.get('input[name="current_password"]').setValue(password)
    await wrapper.get('form').trigger('submit')
    await vi.runAllTimersAsync()
  }

  it('sends the new address and current password and shows the uniform response', async () => {
    await submit()
    expect(changeEmail).toHaveBeenCalledExactlyOnceWith({
      new_email: 'new@example.com',
      current_password: 'current-password',
    })
    expect(wrapper.text()).toContain(
      'If this address can be used, we have sent a confirmation link to it',
    )
    expect(wrapper.find('form').exists()).toBe(false)
  })

  it.each([
    ['bad', 'current-password'],
    ['new@example.com', 'short'],
    ['', ''],
  ])('rejects invalid inputs %s', async (email, password) => {
    await submit(email, password)
    expect(changeEmail).not.toHaveBeenCalled()
    expect(wrapper.findAll('[role=alert]').length).toBeGreaterThan(0)
  })

  it.each(['Invalid current password', 'New email must differ from the current address'])(
    'shows backend error %s',
    async (message) => {
      changeEmail.mockRejectedValueOnce({ response: { data: { detail: message } } })
      await submit()
      expect(wrapper.text()).toContain(message)
      expect(wrapper.find('form').exists()).toBe(true)
    },
  )

  it('prevents duplicate requests while sending', async () => {
    let resolve!: (value: { detail: string }) => void
    changeEmail.mockReturnValueOnce(
      new Promise((done) => {
        resolve = done
      }),
    )
    await submit()
    expect(wrapper.get('button[type="submit"]').attributes('disabled')).toBeDefined()
    await wrapper.get('form').trigger('submit')
    await vi.runAllTimersAsync()
    expect(changeEmail).toHaveBeenCalledTimes(1)
    resolve({ detail: 'Link sent' })
    await vi.runAllTimersAsync()
  })

  it('names both inputs through their labels', () => {
    for (const name of ['new_email', 'current_password']) {
      const input = wrapper.get(`input[name=${name}]`)
      const id = input.attributes('id')
      expect(wrapper.get(`label[for="${id}"]`).text()).not.toBe('')
      expect(input.element.tagName).toBe('INPUT')
    }
    expect(wrapper.get('input[name=current_password]').attributes('autocomplete')).toBe(
      'current-password',
    )
  })
})
