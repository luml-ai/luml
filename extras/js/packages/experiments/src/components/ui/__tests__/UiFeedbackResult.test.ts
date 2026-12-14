import { mount } from '@vue/test-utils'
import { expect, it } from 'vitest'
import UiFeedbackResult from '../UiFeedbackResult.vue'

it('shows counts without a bar and exposes the exact percentage for both outcomes', async () => {
  const wrapper = mount(UiFeedbackResult, { props: { positive: true, count: 4 } })
  expect(wrapper.text()).toContain('(4)')
  expect(wrapper.find('[role="progressbar"]').exists()).toBe(false)
  await wrapper.setProps({ percentage: 65.2 })
  expect(wrapper.get('[role="progressbar"]').attributes('aria-valuenow')).toBe('65.2')
  expect(wrapper.text()).toContain('65%')
  await wrapper.setProps({ positive: false, percentage: 0 })
  expect(wrapper.get('[role="progressbar"]').attributes('aria-valuenow')).toBe('0')
  expect(wrapper.text()).toContain('False')
})
