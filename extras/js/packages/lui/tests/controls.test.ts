// @vitest-environment jsdom
import { enableAutoUnmount, mount } from '@vue/test-utils'
import { afterEach, expect, it, vi } from 'vitest'
import {
  LuiAvatar,
  LuiBadge,
  LuiButton,
  LuiCheckbox,
  LuiFileDropZone,
  LuiInput,
  LuiMessage,
  LuiProgressBar,
  LuiProgressSpinner,
  LuiSegmentedControl,
  LuiSelect,
  LuiSkeleton,
  LuiSlider,
  LuiSwitch,
  LuiTag,
  LuiTextarea,
  LuiToggleButton,
} from '../src'

enableAutoUnmount(afterEach)

it('prevents submitting by default and blocks actions while busy or disabled', async () => {
  const onClick = vi.fn()
  const button = mount(LuiButton, { props: { label: 'Save', onClick } })
  expect(button.attributes('type')).toBe('button')
  await button.trigger('click')
  await button.setProps({ type: 'submit', loading: true })
  expect(button.attributes('type')).toBe('submit')
  expect(button.attributes('aria-busy')).toBe('true')
  expect(button.text()).toContain('Save')
  await button.trigger('click')
  await button.setProps({ loading: false, disabled: true })
  await button.trigger('click')
  expect(onClick).toHaveBeenCalledTimes(1)
})

it('preserves the password while toggling visibility and forwards input attributes', async () => {
  const field = mount(LuiInput, {
    props: { type: 'password', toggleMask: true },
    attrs: { autocomplete: 'current-password' },
  })
  const input = field.get('input')
  expect(input.attributes('autocomplete')).toBe('current-password')
  await input.setValue('example')
  await field.get('button').trigger('click')
  expect(input.attributes('type')).toBe('text')
  expect(input.element.value).toBe('example')
  await field.get('button').trigger('click')
  expect(input.attributes('type')).toBe('password')
  expect(field.emitted('update:modelValue')).toEqual([['example']])
  const text = mount(LuiTextarea)
  await text.get('textarea').setValue('one\ntwo')
  expect(text.emitted('update:modelValue')).toEqual([['one\ntwo']])
})

it('keeps zero, decimals and the empty draft as strings for numeric text inputs', async () => {
  const field = mount(LuiInput, { props: { type: 'number', modelValue: '' } })
  for (const draft of ['0', '0.5', '']) {
    await field.get('input').setValue(draft)
    expect(field.emitted('update:modelValue')?.at(-1)).toEqual([draft])
    await field.setProps({ modelValue: draft })
  }
})

it('emits numeric slider values and forwards the accessible name, step and bounds', async () => {
  const slider = mount(LuiSlider, {
    props: { modelValue: 0, min: 0, max: 1, step: 0.25 },
    attrs: { 'aria-label': 'Smoothing' },
  })
  const input = slider.get<HTMLInputElement>('input[type="range"]')
  expect(input.attributes('aria-label')).toBe('Smoothing')
  expect(input.attributes('step')).toBe('0.25')
  await input.setValue('0.75')
  await input.setValue('2')
  expect(slider.emitted('update:modelValue')).toEqual([[0.75], [1]])
  await slider.setProps({ max: 3, modelValue: 3 })
  expect(input.element.valueAsNumber).toBe(3)
  await slider.setProps({ disabled: true })
  expect(input.element.disabled).toBe(true)
})

it('updates boolean controls and toggles individual values in a checkbox list', async () => {
  for (const component of [LuiSwitch, LuiToggleButton, LuiCheckbox]) {
    const control = mount(component, { props: { modelValue: false } })
    await control.get('button').trigger('click')
    expect(control.emitted('update:modelValue')).toEqual([[true]])
    await control.setProps({ disabled: true })
    await control.get('button').trigger('click')
    expect(control.emitted('update:modelValue')).toHaveLength(1)
  }
  const check = mount(LuiCheckbox, { props: { modelValue: ['a'], value: 'b' } })
  await check.get('button').trigger('click')
  await check.setProps({ modelValue: ['a', 'b'] })
  await check.get('button').trigger('click')
  expect(check.emitted('update:modelValue')).toEqual([[['a', 'b']], [['a']]])
})

it('keeps a required segment selected and skips disabled options', async () => {
  const group = mount(LuiSegmentedControl, {
    props: {
      modelValue: 0,
      options: [
        { label: 'One', value: 0 },
        { label: 'Two', value: 1, disabled: true },
        { label: 'Three', value: 2 },
      ],
    },
  })
  for (const button of group.findAll('button')) await button.trigger('click')
  expect(group.emitted('update:modelValue')).toEqual([[2]])
  await group.setProps({ allowEmpty: true })
  await group.findAll('button')[2].trigger('click')
  expect(group.emitted('update:modelValue')?.at(-1)).toEqual([null])
})

it('renders labels, fallback initials, zero counts and decorative placeholders', () => {
  expect(mount(LuiTag, { props: { value: 'Ready' } }).text()).toBe('Ready')
  expect(mount(LuiAvatar, { props: { label: 'AB' } }).text()).toBe('AB')
  expect(mount(LuiBadge, { props: { value: 0 } }).text()).toBe('0')
  expect(mount(LuiSkeleton).attributes('aria-hidden')).toBe('true')
  expect(mount(LuiProgressSpinner).attributes('role')).toBe('progressbar')
})

it('dismisses messages and reports the close action once', async () => {
  const message = mount(LuiMessage, { props: { closable: true }, slots: { default: 'Saved' } })
  expect(message.get('[role="alert"]').text()).toBe('Saved')
  await message.get('button').trigger('click')
  expect(message.emitted('close')).toHaveLength(1)
  expect(message.text()).toBe('')
})

it('clamps progress and omits the current value for unknown progress', async () => {
  const bar = mount(LuiProgressBar, { props: { value: -5 } })
  expect(bar.attributes('aria-valuenow')).toBe('0')
  await bar.setProps({ value: 110 })
  expect(bar.text()).toBe('100%')
  await bar.setProps({ value: null })
  expect(bar.attributes('aria-valuenow')).toBeUndefined()
  expect(bar.text()).toBe('')
})

it('checks extensions, MIME types and CSV fallback before accepting drops', async () => {
  const zone = mount(LuiFileDropZone, {
    props: { accept: ['.json', 'image/*', 'text/csv', 'application/pdf'] },
  })
  const files = [
    new File([], 'empty.JSON'),
    new File([], 'a.png', { type: 'image/png' }),
    new File([], 'data.CSV'),
    new File([], 'doc', { type: 'application/pdf' }),
  ]
  const bad = new File([], 'fake.json.txt', { type: 'text/plain' })
  for (const file of [...files, bad])
    await zone.trigger('drop', { dataTransfer: { files: [file] } })
  expect(zone.emitted('update:modelValue')).toEqual(files.map((file) => [file]))
  expect(zone.emitted('reject')).toEqual([[bad]])
  expect(zone.get('[role="alert"]').text()).toBeTruthy()
  await zone.trigger('drop', { dataTransfer: { files: [] } })
  expect(zone.emitted('update:modelValue')).toHaveLength(4)
})

it('keeps a selected file during progress and disabled states, supports removal and retry', async () => {
  const file = new File([], 'example.csv')
  const zone = mount(LuiFileDropZone, { props: { modelValue: file, progress: 0 } })
  expect(zone.get('[role="progressbar"]').attributes('aria-valuenow')).toBe('0')
  await zone.trigger('drop', { dataTransfer: { files: [file] } })
  await zone.setProps({ progress: undefined, disabled: true })
  await zone.trigger('drop', { dataTransfer: { files: [file] } })
  expect(zone.emitted('update:modelValue')).toBeUndefined()
  await zone.setProps({ disabled: false })
  expect(zone.text()).toContain(file.name)
  await zone.get('button').trigger('click')
  expect(zone.emitted('update:modelValue')).toEqual([[null]])
  await zone.setProps({ modelValue: null, progress: 50, error: 'Upload failed' })
  expect(zone.get('[role="alert"]').text()).toContain('Upload failed')
  expect(zone.get('input').attributes('disabled')).toBeUndefined()
})

it('prevents link actions while loading and restores the destination afterwards', async () => {
  const onClick = vi.fn()
  const link = mount(LuiButton, { props: { href: '#details', loading: true, onClick } })
  expect(link.get('a').attributes('href')).toBeUndefined()
  await link.trigger('click')
  expect(onClick).not.toHaveBeenCalled()
  await link.setProps({ loading: false })
  expect(link.attributes('href')).toBe('#details')
  expect(link.get('a').element.draggable).toBe(false)
  await link.trigger('click')
  expect(onClick).toHaveBeenCalledOnce()
})

it('announces an indeterminate upload and accepts a retry after a rejected drop', async () => {
  const zone = mount(LuiFileDropZone, {
    props: { loading: true, loadingMessage: 'Processing', accept: ['.csv'] },
  })
  expect(zone.get('[role="progressbar"]').attributes('aria-valuenow')).toBeUndefined()
  expect(zone.text()).toContain('Processing')
  await zone.setProps({ loading: false })
  await zone.trigger('drop', { dataTransfer: { files: [new File([], 'bad.txt')] } })
  expect(zone.emitted('update:modelValue')).toBeUndefined()
  const file = new File([], 'valid.csv')
  await zone.trigger('drop', { dataTransfer: { files: [file] } })
  expect(zone.emitted('update:modelValue')).toEqual([[file]])
  expect(zone.find('[role="alert"]').exists()).toBe(false)
  expect(zone.text()).toContain('valid.csv')
})

it('displays metadata after processing without retaining the original file', async () => {
  const zone = mount(LuiFileDropZone, { props: { inputId: 'csv', modelValue: null } })
  expect(zone.get('input').attributes('id')).toBe('csv')
  const file = new File(['data'], 'raw.csv')
  await zone.trigger('drop', { dataTransfer: { files: [file] } })
  expect(zone.emitted('update:modelValue')).toEqual([[file]])
  await zone.setProps({ modelValue: { name: 'processed.csv', size: 1024 } })
  expect(zone.text()).toContain('processed.csv')
  expect(zone.text()).toContain('1.000 KB')
  await zone.get('button').trigger('click')
  expect(zone.emitted('update:modelValue')?.at(-1)).toEqual([null])
  await zone.setProps({ modelValue: null })
  expect(zone.find('input').exists()).toBe(true)
})

it('shows custom selections only while a multi-select has a value and is closed', async () => {
  const select = mount(LuiSelect, {
    props: { options: [{ value: 1, label: 'One' }], modelValue: [1], multiple: true },
    slots: { selection: '<strong>One selected</strong>' },
  })
  expect(select.get('strong').text()).toBe('One selected')
  expect(select.findComponent(LuiTag).exists()).toBe(false)
  await select.get('input').trigger('click')
  expect(select.find('strong').exists()).toBe(false)
  expect(select.getComponent(LuiTag).text()).toBe('One')
  await select.get('input').trigger('keydown', { key: 'Escape' })
  await select.setProps({ modelValue: [] })
  expect(select.find('strong').exists()).toBe(false)
  expect(select.findComponent(LuiTag).exists()).toBe(false)
})

it('renders compact multi-selection labels and custom single selections', async () => {
  const options = [
    { value: 1, label: 'One' },
    { value: 2, label: 'Two' },
  ]
  const multi = mount(LuiSelect, {
    props: { options, modelValue: [2, 1], multiple: true, compact: true },
  })
  expect(multi.get('input').element.value).toBe('Two, One')
  expect(multi.findComponent(LuiTag).exists()).toBe(false)
  const single = mount(LuiSelect, {
    props: { options, modelValue: 2 },
    slots: { value: '<template #value="{option}"><strong>{{option.label}}</strong></template>' },
  })
  expect(single.get('strong').text()).toBe('Two')
  await single.setProps({ modelValue: null })
  expect(single.find('strong').exists()).toBe(false)
})
