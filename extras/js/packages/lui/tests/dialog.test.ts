// @vitest-environment jsdom
import { enableAutoUnmount, flushPromises, mount } from '@vue/test-utils'
import { afterEach, expect, it, vi } from 'vitest'
import { h } from 'vue'
import { LuiDialog, LuiDrawer } from '../src'

enableAutoUnmount(afterEach)

it('keeps drawer body padding by default and allows split panes to reach the edges', async () => {
  const view = mount(LuiDrawer, {
    props: { visible: true, title: 'Details' },
    slots: { default: '<section />' },
  })
  await flushPromises()
  const body = document.querySelector('[role="dialog"] section')!.parentElement!
  expect(body.classList.contains('flush')).toBe(false)
  await view.setProps({ flush: true })
  expect(body.classList.contains('flush')).toBe(true)
})

it('allows replacing the close icon without replacing the accessible close button', async () => {
  const view = mount(LuiDialog, {
    props: { visible: true, header: 'Parameters' },
    slots: { 'close-icon': () => h('span', '−') },
  })
  await flushPromises()
  const close = document.querySelector<HTMLButtonElement>(
    '[role="dialog"] button[aria-label="Close"]',
  )!
  expect(close.textContent).toBe('−')
  close.click()
  await flushPromises()
  expect(view.emitted('update:visible')).toEqual([[false]])
})

it('explains why a read-only drawer action is disabled', async () => {
  const view = mount(LuiDrawer, {
    props: {
      visible: true,
      title: 'Settings',
      footerActions: {
        rightButton: { props: { label: 'Save', disabled: true }, tooltip: 'Read only' },
      },
    },
  })
  await flushPromises()
  const save = document.querySelector<HTMLButtonElement>('[role="dialog"] button:disabled')!
  expect(save.textContent).toContain('Save')
  save.dispatchEvent(new Event('pointermove'))
  await vi.waitFor(() =>
    expect(document.querySelector('[role="tooltip"]')?.textContent).toBe('Read only'),
  )
  await view.setProps({
    footerActions: { rightButton: { props: { label: 'Save' }, tooltip: null } },
  })
  expect(document.querySelector('[role="tooltip"]')).toBeNull()
  expect(save.disabled).toBe(false)
})
