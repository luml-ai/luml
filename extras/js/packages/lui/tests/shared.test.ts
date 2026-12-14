// @vitest-environment jsdom
import { enableAutoUnmount, flushPromises, mount } from '@vue/test-utils'
import { afterEach, expect, it, vi } from 'vitest'
import { EditorView } from '@codemirror/view'
import {
  LuiCodeView,
  LuiColumnPicker,
  LuiCopyableValue,
  LuiSelect,
  LuiServices,
  LuiTagsInput,
  LuiValueView,
  MarkdownRendererKey,
} from '../src'
import { valueRows } from '../src/value'

enableAutoUnmount(afterEach)
afterEach(() => {
  vi.useRealTimers()
  vi.unstubAllGlobals()
})

const global = { plugins: [LuiServices] }

it('waits for a successful write before acknowledging a copy and isolates button events', async () => {
  vi.useFakeTimers()
  let finish!: () => void
  const pending = new Promise<void>((resolve) => {
    finish = resolve
  })
  const writeText = vi.fn(() => pending)
  vi.stubGlobal('navigator', { clipboard: { writeText } })
  const wrapper = mount(LuiCopyableValue, { props: { value: 'sample', variant: 'icon' }, global })
  expect(wrapper.text()).toBe('')
  const button = wrapper.get('button')
  const listener = vi.fn()
  for (const event of ['pointerdown', 'mousedown', 'click']) {
    wrapper.element.addEventListener(event, listener)
    await button.trigger(event)
  }
  expect(listener).not.toHaveBeenCalled()
  expect(writeText).toHaveBeenCalledExactlyOnceWith('sample')
  expect(button.attributes('aria-label')).toBe('Copy')
  finish()
  await vi.advanceTimersByTimeAsync(0)
  expect(button.attributes('aria-label')).toBe('Copied')
  await vi.runAllTimersAsync()
  expect(button.attributes('aria-label')).toBe('Copy')
})

it('forwards field attributes and blocks keyboard and pointer removal when disabled', async () => {
  const wrapper = mount(LuiTagsInput, {
    props: { modelValue: ['a'], items: ['a', 'b'], disabled: true, invalid: true },
    attrs: { id: 'my-tags', 'aria-describedby': 'error' },
  })
  const input = wrapper.get('#my-tags')
  expect(input.attributes('disabled')).toBeDefined()
  expect(input.attributes('aria-invalid')).toBe('true')
  expect(input.attributes('aria-describedby')).toBe('error')
  await input.trigger('keydown', { key: 'Backspace' })
  expect(wrapper.find('[aria-label="Remove a"]').exists()).toBe(false)
  expect(wrapper.emitted('update:modelValue')).toBeUndefined()
})

it('navigates tags from the input and protects locked values from keyboard deletion', async () => {
  const wrapper = mount(LuiTagsInput, {
    attachTo: document.body,
    props: { modelValue: ['locked', 'editable'], items: [], disabledValues: ['locked'] },
  })
  const input = wrapper.get('input')
  const [locked, editable] = wrapper.findAll('.chip')
  input.element.focus()
  await flushPromises()
  await input.trigger('keydown', { key: 'ArrowLeft' })
  expect(document.activeElement).toBe(editable.element)
  await editable.trigger('keydown', { key: 'ArrowLeft' })
  expect(document.activeElement).toBe(locked.element)
  await locked.trigger('keydown', { key: 'Backspace' })
  expect(wrapper.emitted('update:modelValue')).toBeUndefined()
  await locked.trigger('keydown', { key: 'ArrowRight' })
  expect(document.activeElement).toBe(editable.element)
  await editable.trigger('keydown', { key: 'Delete' })
  expect(wrapper.emitted('update:modelValue')).toEqual([[['locked']]])
})

it('shows indented objects, copies compact JSON, and supports initial YAML', async () => {
  const writeText = vi.fn().mockResolvedValue(undefined)
  vi.stubGlobal('navigator', { clipboard: { writeText } })
  const text = { role: 'user', tokens: 4 }
  const wrapper = mount(LuiValueView, { props: { text, title: 'Input' }, global })
  expect(wrapper.text()).toContain(JSON.stringify(text, null, 2))
  await wrapper.get('button[aria-label="Copy"]').trigger('click')
  expect(writeText).toHaveBeenCalledExactlyOnceWith(JSON.stringify(text))
  const yaml = mount(LuiValueView, { props: { text, title: '', initialType: 'yaml' }, global })
  expect(yaml.get('pre').text()).toBe('role: user\ntokens: 4')
})

it('keeps large IDs intact in JSON and falls back to raw text for invalid JSON', async () => {
  const text = '{"id":9007199254740993}'
  const wrapper = mount(LuiValueView, {
    props: { text, title: 'Value', initialType: 'json' },
    global,
  })
  expect(wrapper.get('pre').text()).toContain('9007199254740993')
  await wrapper.setProps({ text: '{invalid' })
  expect(wrapper.text()).toContain('{invalid')
  expect(wrapper.getComponent(LuiSelect).props('modelValue')).toBe('raw')
})

it.each([false, true])(
  'sanitizes Markdown before display with a custom renderer of %s',
  async (custom) => {
    const html =
      '<b>safe</b><img src="x" onerror="bad()"><script>bad()</script><a href="javascript:bad()">link</a>'
    const wrapper = mount(LuiValueView, {
      props: { text: custom ? 'original' : html, title: 'Message', initialType: 'markdown' },
      global: { ...global, provide: custom ? { [MarkdownRendererKey]: () => html } : {} },
    })
    await vi.dynamicImportSettled()
    await flushPromises()
    expect(wrapper.get('b').text()).toBe('safe')
    expect(wrapper.find('script, [onerror], a[href]').exists()).toBe(false)
  },
)

it('reports failed or empty Markdown and recovers when the source changes', async () => {
  const render = (source: string): string => {
    if (source === 'bad') throw new Error('private renderer details')
    return source
  }
  const wrapper = mount(LuiValueView, {
    props: { text: 'bad', title: 'Message', initialType: 'markdown' },
    global: { ...global, provide: { [MarkdownRendererKey]: render } },
  })
  await vi.dynamicImportSettled()
  await flushPromises()
  expect(wrapper.get('[role=alert]').text()).toBe('Could not display Markdown.')
  await wrapper.setProps({ text: '<script>bad()</script>' })
  expect(wrapper.get('[role=alert]').text()).toBe('Could not display Markdown.')
  await wrapper.setProps({ text: '<b>valid</b>' })
  expect(wrapper.find('[role=alert]').exists()).toBe(false)
  expect(wrapper.get('b').text()).toBe('valid')
})

it('previews only above 2,000 characters, counts UTF-8 bytes and never splits a surrogate pair', async () => {
  const wrapper = mount(LuiValueView, {
    props: { text: 'a'.repeat(2000), title: 'Message' },
    global,
  })
  expect(wrapper.text()).toContain('a'.repeat(2000))
  expect(wrapper.text()).not.toContain('Show all')
  const prefix = 'a'.repeat(1999)
  await wrapper.setProps({ text: prefix + '😀'.repeat(1024) + 'end' })
  expect(wrapper.text()).toContain(prefix)
  expect(wrapper.text()).not.toMatch(/\ud83d|end/)
  expect(wrapper.text()).toContain('First 2,000 characters of 6.0 KB.')
  expect(wrapper.findComponent(LuiSelect).exists()).toBe(false)
})

it.each([1024 * 1024 - 1, 1024 * 1024])(
  'limits formatting by byte size at %i bytes',
  async (bytes) => {
    const text = 'é'.repeat(Math.floor(bytes / 2)) + 'a'.repeat(bytes % 2)
    const wrapper = mount(LuiValueView, { props: { text, title: 'Log' }, global })
    await wrapper
      .findAll('button')
      .find((button) => button.text() === 'Show all')!
      .trigger('click')
    const options = wrapper.getComponent(LuiSelect).props('options')
    expect(options.filter((item) => !item.disabled).map((item) => item.label)).toEqual(
      bytes < 1024 * 1024 ? ['YAML', 'Markdown', 'Raw'] : ['Raw'],
    )
  },
)

it('wraps long lines without losing empty lines or splitting characters', () => {
  const text = 'a'.repeat(999) + '😀' + 'b'.repeat(1000)
  expect(valueRows(text + '\n\nend\n')).toEqual([
    'a'.repeat(999),
    '😀' + 'b'.repeat(998),
    'bb',
    '',
    'end',
    '',
  ])
})

it('preserves mixed line endings, supports language changes and never echoes model replacements', async () => {
  const wrapper = mount(LuiCodeView, {
    props: { modelValue: 'a\r\nb\nc\rd', language: null },
  })
  await vi.dynamicImportSettled()
  await flushPromises()
  const view = EditorView.findFromDOM(wrapper.get('.cm-content').element as HTMLElement)!
  view.dispatch({ changes: { from: 1, insert: '!\nextra' } })
  expect(wrapper.emitted('update:modelValue')).toEqual([['a!\r\nextra\r\nb\nc\rd']])
  await wrapper.setProps({ modelValue: '<p>Hello</p>\r\n', language: 'html', readonly: true })
  expect(view.state.readOnly).toBe(true)
  expect(wrapper.findAll('.cm-line span').map((span) => span.text())).toContain('p')
  expect(wrapper.emitted('update:modelValue')).toHaveLength(1)
  await wrapper.setProps({ language: null, readonly: false })
  expect(view.state.readOnly).toBe(false)
  expect(wrapper.findAll('.cm-line span')).toHaveLength(0)
  view.dispatch({ changes: { from: 3, insert: '\n' } })
  expect(wrapper.emitted('update:modelValue')?.at(-1)).toEqual(['<p>\r\nHello</p>\r\n'])
})

it('requires a visible column and refreshes the draft when the available columns change', async () => {
  const wrapper = mount(LuiColumnPicker, {
    props: { columns: ['A', 'B'], selectedColumns: ['B'] },
    global: {
      stubs: {
        PopoverPortal: { template: '<slot />' },
        PopoverContent: { template: '<slot />' },
        PopoverArrow: true,
      },
    },
  })
  await wrapper.get('button').trigger('click')
  await flushPromises()
  const apply = wrapper.findAll('button').find((button) => button.text() === 'Apply')!
  await wrapper.get('[aria-label="B"]').trigger('click')
  expect(apply.attributes('disabled')).toBeDefined()
  expect(wrapper.emitted('edit')).toBeUndefined()
  await wrapper.setProps({ columns: ['C', 'D'], selectedColumns: ['D'] })
  expect(wrapper.find('[aria-label="B"]').exists()).toBe(false)
  expect(wrapper.get('[aria-label="D"]').attributes('aria-checked')).toBe('true')
  await apply.trigger('click')
  expect(wrapper.emitted('edit')).toEqual([[['D']]])
})
