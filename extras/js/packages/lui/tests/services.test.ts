// @vitest-environment jsdom
import { enableAutoUnmount, flushPromises, mount } from '@vue/test-utils'
import { afterEach, expect, it, vi } from 'vitest'
import { defineComponent, h, nextTick } from 'vue'
import { LuiConfirmDialog, LuiServices, LuiToast, useConfirm, useToast, vTooltip } from '../src'

enableAutoUnmount(afterEach)
afterEach(() => vi.useRealTimers())

it('routes a nested request to one matching host in its own app and settles only once', async () => {
  const accept = vi.fn()
  const reject = vi.fn()
  const onHide = vi.fn()
  const evals = defineComponent({
    setup() {
      const confirm = useConfirm()
      return () =>
        h('button', {
          onClick: () =>
            confirm.require({
              group: 'delete',
              header: 'Remove eval?',
              message: '<b>Run 1</b>',
              accept,
              reject,
              onHide,
            }),
        })
    },
  })
  const app = {
    template:
      '<main><Evals/><LuiConfirmDialog/><LuiConfirmDialog group="delete" class="deletion"/></main>',
    components: { Evals: evals, LuiConfirmDialog },
  }
  const global = { plugins: [LuiServices] }
  const first = mount(app, { global })
  mount(app, { global })
  await first.get('button').trigger('click')
  const dialogs = document.querySelectorAll('[role="alertdialog"]')
  expect(dialogs).toHaveLength(1)
  expect(dialogs[0].classList).toContain('deletion')
  expect(dialogs[0].textContent).toContain('<b>Run 1</b>')
  const yes = Array.from(dialogs[0].querySelectorAll('button')).find(
    (button) => button.textContent === 'Yes',
  )!
  yes.click()
  yes.click()
  await flushPromises()
  expect(accept).toHaveBeenCalledTimes(1)
  expect(reject).not.toHaveBeenCalled()
  expect(onHide).not.toHaveBeenCalled()
  expect(document.querySelector('[role="alertdialog"]')).toBeNull()
})

it('cancels delayed tooltips, updates text safely and preserves existing descriptions', async () => {
  vi.useFakeTimers()
  const view = mount(
    {
      directives: { tooltip: vTooltip },
      props: { text: String },
      template:
        '<button aria-describedby="hint" v-tooltip.left="{ value: text, showDelay: 400 }" />',
    },
    { props: { text: 'Original' } },
  )
  await view.trigger('pointermove')
  await vi.advanceTimersByTimeAsync(399)
  expect(document.querySelector('[role=tooltip]')).toBeNull()
  await view.trigger('pointerleave')
  await vi.advanceTimersByTimeAsync(400)
  expect(document.querySelector('[role=tooltip]')).toBeNull()
  await view.trigger('pointermove')
  await vi.advanceTimersByTimeAsync(400)
  const tip = document.querySelector('[role=tooltip]')!
  expect(tip.textContent).toBe('Original')
  expect(view.attributes('aria-describedby')).toBe('hint ' + tip.id)
  await view.setProps({ text: '<img src="bad">' })
  expect(tip.textContent).toBe('<img src="bad">')
  expect(tip.children).toHaveLength(0)
  await view.setProps({ text: '' })
  expect(document.querySelector('[role=tooltip]')).toBeNull()
  expect(view.attributes('aria-describedby')).toBe('hint')
  await view.setProps({ text: 'Restored' })
  await view.trigger('pointerleave')
  await view.trigger('pointermove')
  view.unmount()
  await vi.advanceTimersByTimeAsync(400)
  expect(document.querySelector('[role=tooltip]')).toBeNull()
})

it('ignores touch and cancels pending tooltips before they appear', async () => {
  vi.useFakeTimers()
  const view = mount({
    directives: { tooltip: vTooltip },
    template: `<button v-tooltip="{ value: 'Save', showDelay: 400 }" />`,
  })
  await view.trigger('focus')
  await view.trigger('pointermove', { pointerType: 'touch' })
  await vi.advanceTimersByTimeAsync(400)
  expect(document.querySelector('[role=tooltip]')).toBeNull()
  for (const event of ['pointerdown', 'scroll', 'click']) {
    await view.trigger('pointermove')
    window.dispatchEvent(new Event(event))
    await vi.advanceTimersByTimeAsync(400)
    expect(document.querySelector('[role=tooltip]')).toBeNull()
    await view.trigger('pointerleave')
  }
})

it('keeps a toast without a lifetime until cleared and escapes untrusted details', async () => {
  vi.useFakeTimers()
  const view = mount(
    {
      setup() {
        const toast = useToast()
        toast.add({ detail: '<a>Details</a>', severity: 'warn', closable: false })
        return () => [h(LuiToast), h('button', { onClick: toast.removeAllGroups }, 'Clear')]
      },
    },
    { global: { plugins: [LuiServices] } },
  )
  await nextTick()
  await vi.advanceTimersByTimeAsync(60000)
  const toast = document.querySelector('.lui-toasts li')
  expect(toast?.getAttribute('data-severity')).toBe('warn')
  expect(toast?.textContent).toContain('<a>Details</a>')
  expect(toast?.querySelector('a,button')).toBeNull()
  await view.get('button').trigger('click')
  expect(document.querySelector('.lui-toasts li')).toBeNull()
})

it('runs the toast action without interpreting the label as markup', async () => {
  const onClick = vi.fn()
  mount(
    {
      setup() {
        useToast().add({ action: { label: '<b>Open</b>', onClick }, closable: false })
        return () => h(LuiToast)
      },
    },
    { global: { plugins: [LuiServices] } },
  )
  await nextTick()
  const action = document.querySelector<HTMLButtonElement>('.lui-toasts button')
  expect(action?.textContent).toBe('<b>Open</b>')
  action?.click()
  expect(onClick).toHaveBeenCalledOnce()
})
