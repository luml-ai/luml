import { enableAutoUnmount, flushPromises, mount } from '@vue/test-utils'
import { afterEach, expect, it, vi } from 'vitest'
import { LuiServices, LuiToast } from '@luml/lui'
import MCopyButton from '@/components/MCopyButton.vue'

enableAutoUnmount(afterEach)
afterEach(() => {
  vi.unstubAllGlobals()
  Reflect.deleteProperty(document, 'execCommand')
})

it('copies through the iframe fallback and reports failures without opening the row', async () => {
  vi.stubGlobal('navigator', {
    clipboard: { writeText: vi.fn().mockRejectedValue(new Error('Denied')) },
  })
  const copy = vi.fn(() => document.querySelector('textarea')?.value === 'evt-00001')
  Object.defineProperty(document, 'execCommand', { configurable: true, value: copy })
  const onClick = vi.fn()
  const wrapper = mount(
    {
      components: { MCopyButton, LuiToast },
      setup: () => ({ onClick }),
      template: `<div @click="onClick"><MCopyButton text="evt-00001" label="request ID" /><LuiToast /></div>`,
    },
    { attachTo: document.body, global: { plugins: [LuiServices] } },
  )
  const button = wrapper.get('[aria-label="Copy request ID"]')
  await button.trigger('click')
  await flushPromises()
  expect(copy).toHaveBeenCalledWith('copy')
  expect(button.attributes('aria-label')).toBe('request ID copied')
  expect(document.querySelector('textarea')).toBeNull()

  copy.mockReturnValue(false)
  await button.trigger('click')
  await flushPromises()
  expect(button.attributes('aria-label')).toBe('Copy request ID')
  expect(document.body.textContent).toContain('Failed to copy to clipboard')
  expect(onClick).not.toHaveBeenCalled()
})
