// @vitest-environment jsdom
import { enableAutoUnmount, mount } from '@vue/test-utils'
import { afterEach, expect, it } from 'vitest'
import { h } from 'vue'
import LuiAccordion from '../src/LuiAccordion.vue'
import LuiPaginator from '../src/LuiPaginator.vue'
import LuiStepper from '../src/LuiStepper.vue'
import LuiTabs from '../src/LuiTabs.vue'

enableAutoUnmount(afterEach)

it('sends zero-based page events and corrects the offset when filtered results shrink', async () => {
  const view = mount(LuiPaginator, {
    props: { rows: 10, totalRecords: 32, alwaysShow: false },
  })
  await view.get('[aria-label="Last Page"]').trigger('click')
  expect(view.emitted('update:first')).toEqual([[30]])
  expect(view.emitted('page')).toEqual([[{ page: 3, first: 30, rows: 10, pageCount: 4 }]])
  await view.setProps({ totalRecords: 8 })
  expect(view.emitted('page')?.at(-1)).toEqual([{ page: 0, first: 0, rows: 10, pageCount: 1 }])
  expect(view.isVisible()).toBe(false)
})

it('rejects attempts to jump over a linear step or open a disabled step from the panel', async () => {
  const view = mount(LuiStepper, {
    props: {
      linear: true,
      items: [{ label: 'One' }, { label: 'Two', disabled: true }, { label: 'Three' }],
    },
    slots: {
      default: ({ activate }: { activate: (step: number) => void }) =>
        [0, 2, 3].map((step) => h('button', { class: 'jump', onClick: () => activate(step) })),
    },
  })
  for (const action of view.findAll('.jump')) await action.trigger('click')
  expect(view.emitted('update:modelValue')).toBeUndefined()
})

it('collapses the previous accordion section in single mode and allows closing all', async () => {
  const view = mount(LuiAccordion, {
    props: {
      items: [
        { label: 'A', value: 'a' },
        { label: 'B', value: 'b' },
      ],
    },
  })
  const [a, b] = view.findAll('button')
  await a.trigger('click')
  await b.trigger('click')
  expect(a.attributes('aria-expanded')).toBe('false')
  expect(b.attributes('aria-expanded')).toBe('true')
  await b.trigger('click')
  expect(b.attributes('aria-expanded')).toBe('false')
})

it('applies small sizing to the tab triggers only when requested', async () => {
  const view = mount(LuiTabs, { props: { items: [{ label: 'Code', value: 'code' }] } })
  expect(view.get('[role="tab"]').classes()).not.toContain('small')
  await view.setProps({ size: 'small' })
  expect(view.get('[role="tab"]').classes()).toContain('small')
})

it('supports panel-free route tabs and honors a numeric zero selection', () => {
  const view = mount(LuiTabs, {
    props: {
      modelValue: 0,
      items: [
        { label: 'A', value: 1 },
        { label: 'B', value: 0 },
      ],
    },
  })
  expect(view.get('[aria-selected="true"]').text()).toBe('B')
  expect(view.find('[role="tabpanel"]').exists()).toBe(false)
})
