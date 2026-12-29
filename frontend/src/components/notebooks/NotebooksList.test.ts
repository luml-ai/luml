import { mount } from '@vue/test-utils'
import { afterEach, expect, it, vi } from 'vitest'
import NotebooksList from './NotebooksList.vue'
import NotebookCreateUpdateForm from './NotebookCreateUpdateForm.vue'

vi.mock('@/stores/notebooks', () => ({
  useNotebooksStore: () => ({
    notebooks: [{ name: 'jl_saved', fullname: 'Saved', version: 1, createdAt: 1 }],
  }),
}))

afterEach(() => {
  vi.useRealTimers()
})

it('expands and collapses the models of an instance with no files', async () => {
  const wrapper = mount(NotebooksList, { global: { stubs: { NotebookListActions: true } } })
  const toggle = wrapper.get('[aria-label="Models for Saved"]')
  expect(toggle.attributes('aria-expanded')).toBe('false')
  await toggle.trigger('click')
  expect(toggle.attributes('aria-expanded')).toBe('true')
  expect(wrapper.text()).toContain('No models added yet.')
  await toggle.trigger('click')
  expect(wrapper.text()).not.toContain('No models added yet.')
  wrapper.unmount()
})

it('validates a renamed instance on submit and sends only the corrected name', async () => {
  vi.useFakeTimers({ toFake: ['setTimeout', 'clearTimeout'] })
  const wrapper = mount(NotebookCreateUpdateForm, {
    props: { initialData: { fullname: 'Saved' }, updateMode: true },
  })
  const input = wrapper.get<HTMLInputElement>('input')
  expect(input.element.value).toBe('Saved')
  await input.setValue('ab')
  await vi.runAllTimersAsync()
  expect(wrapper.find('[role="alert"]').exists()).toBe(false)
  await wrapper.get('form').trigger('submit')
  await vi.runAllTimersAsync()
  expect(wrapper.get('[role="alert"]').text()).toContain('3')
  expect(wrapper.emitted('submit')).toBeUndefined()
  await input.setValue('Saved copy')
  await wrapper.get('form').trigger('submit')
  await vi.runAllTimersAsync()
  expect(wrapper.emitted('submit')).toEqual([[{ fullname: 'Saved copy' }]])
  wrapper.unmount()
})
