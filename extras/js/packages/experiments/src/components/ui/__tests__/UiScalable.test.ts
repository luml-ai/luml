import { afterEach, expect, it } from 'vitest'
import { enableAutoUnmount, flushPromises, mount } from '@vue/test-utils'
import UiScalable from '../UiScalable.vue'

enableAutoUnmount(afterEach)

it('keeps the original in place while expanded and emits a minimize request', async () => {
  const wrapper = mount(UiScalable, {
    props: { title: 'Model parameters', modelValue: false },
    slots: { default: 'Summary', scaled: 'Full parameters' },
  })
  expect(document.querySelector('[role="dialog"]')).toBeNull()
  await wrapper.setProps({ modelValue: true })
  await flushPromises()
  expect(wrapper.text()).toContain('Summary')
  const dialog = document.querySelector<HTMLElement>('[role="dialog"]')!
  expect(dialog.style.width).toBe('100vw')
  expect(dialog.textContent).toContain('MODEL PARAMETERS')
  expect(dialog.textContent).toContain('Full parameters')
  const minimize = dialog.querySelector<HTMLButtonElement>('[aria-label="Close"]')!
  expect(minimize.querySelector('.lucide-minimize-2')).toBeTruthy()
  minimize.click()
  await flushPromises()
  expect(wrapper.emitted('update:modelValue')).toEqual([[false]])
})
