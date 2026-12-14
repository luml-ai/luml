import { expect } from 'vitest'
import { flushPromises, type VueWrapper } from '@vue/test-utils'

export async function closeNestedViewer(wrapper: VueWrapper): Promise<void> {
  const showAll = Array.from(document.querySelectorAll('button')).find(
    (button) => button.textContent === 'Show all',
  )
  showAll!.click()
  await flushPromises()
  expect(document.querySelectorAll('[role="dialog"]')).toHaveLength(2)
  const rows = document.querySelectorAll('[aria-label="Value lines"] [role="listitem"]')
  expect(rows.length).toBeGreaterThan(0)
  expect(rows.length).toBeLessThan(100)

  window.dispatchEvent(new KeyboardEvent('keydown', { key: 'Escape' }))
  await flushPromises()
  expect(document.querySelectorAll('[role="dialog"]')).toHaveLength(1)
  expect(wrapper.emitted('update:visible')).toBeUndefined()
  window.dispatchEvent(new KeyboardEvent('keydown', { key: 'Escape' }))
  await flushPromises()
  expect(wrapper.emitted('update:visible')).toEqual([[false]])
}
