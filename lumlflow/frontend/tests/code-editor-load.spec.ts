import { afterEach, beforeEach, expect, it, vi } from 'vitest'
import { flushPromises, mount } from '@vue/test-utils'
import UiCodeEditor from '@/components/ui/code-editor/UiCodeEditor.vue'
import { mountCodeEditor } from '@/components/ui/code-editor/code-editor.const'

vi.mock('@/components/ui/code-editor/code-editor.const', async (importOriginal) => {
  const actual =
    await importOriginal<typeof import('@/components/ui/code-editor/code-editor.const')>()
  return { mountCodeEditor: vi.fn(actual.mountCodeEditor) }
})

const mountEditor = vi.mocked(mountCodeEditor)
const fail = () => {
  throw new Error('Editor unavailable')
}
beforeEach(() => {
  vi.useFakeTimers()
  mountEditor.mockReset()
})
afterEach(() => vi.useRealTimers())

it('retries a failed load with the latest code and marks the changed line', async () => {
  mountEditor.mockImplementationOnce(fail)
  const wrapper = mount(UiCodeEditor, { props: { modelValue: 'first' } })
  await flushPromises()
  await wrapper.setProps({ modelValue: 'first\nsecond', changedLines: [2] })
  await vi.advanceTimersByTimeAsync(1000)
  await flushPromises()
  expect(mountEditor).toHaveBeenCalledTimes(2)
  expect(wrapper.get('.cm-content').text()).toContain('second')
  expect(wrapper.get('.cm-changed-gutter').text()).toBe('2')
  await wrapper.setProps({ changedLines: [] })
  expect(wrapper.find('.cm-changed-gutter').exists()).toBe(false)
  wrapper.unmount()
})

it('bounds retries and falls back to editable plain text, respecting read-only mode', async () => {
  mountEditor.mockImplementation(fail)
  const wrapper = mount(UiCodeEditor, { props: { modelValue: 'original' } })
  await flushPromises()
  await vi.advanceTimersByTimeAsync(5000)
  await flushPromises()
  expect(mountEditor).toHaveBeenCalledTimes(3)
  await wrapper.get('textarea').setValue('draft')
  expect(wrapper.emitted('update:modelValue')).toEqual([['draft']])
  await wrapper.setProps({ readonly: true, modelValue: 'draft' })
  expect(wrapper.find('textarea').exists()).toBe(false)
  expect(wrapper.get('pre').text()).toBe('draft')
  wrapper.unmount()
})

it('stops retrying on unmount', async () => {
  mountEditor.mockImplementation(fail)
  const wrapper = mount(UiCodeEditor, { props: { modelValue: '' } })
  await flushPromises()
  wrapper.unmount()
  await vi.advanceTimersByTimeAsync(5000)
  expect(mountEditor).toHaveBeenCalledOnce()
})
