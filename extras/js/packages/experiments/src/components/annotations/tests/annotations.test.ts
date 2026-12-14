import { LuiConfirmDialog, LuiSelect, LuiServices, LuiToast } from '@luml/lui'
import { enableAutoUnmount, flushPromises, mount, type VueWrapper } from '@vue/test-utils'
import { afterEach, expect, it, vi } from 'vitest'
import { h, nextTick } from 'vue'
import { AnnotationKind, AnnotationValueType, type Annotation } from '../annotations.interface'
import AnnotationAddDialog from '../AnnotationAddDialog.vue'
import AnnotationForm from '../form/AnnotationForm.vue'
import { SCHEMA } from '../form/data'
import AnnotationsViewList from '../view/AnnotationsViewList.vue'

const store = vi.hoisted(() => ({
  isEditAvailable: true,
  deleteEvalAnnotation: vi.fn(),
  updateEvalAnnotation: vi.fn(),
}))

vi.mock('@/store/annotations', () => ({ useAnnotationsStore: () => store }))

Element.prototype.scrollIntoView ??= vi.fn()

enableAutoUnmount(afterEach)
afterEach(() => vi.useRealTimers())

const annotation: Annotation = {
  id: 'a1',
  name: 'Accuracy',
  value_type: AnnotationValueType.BOOL,
  annotation_kind: AnnotationKind.FEEDBACK,
  value: false,
  user: 'Ada',
  created_at: '2025-01-01T00:00:00Z',
  rationale: null,
}

function byText(selector: string, label: string): HTMLElement {
  const match = Array.from(document.querySelectorAll<HTMLElement>(selector)).find(
    (element) => element.textContent?.trim() === label,
  )
  if (!match) throw new Error(`Missing ${selector} with text ${label}`)
  return match
}

it('associates zod errors with their fields and submits new feedback using the drawer footer', async () => {
  vi.useFakeTimers()
  const view = mount(AnnotationAddDialog, {
    props: { visible: true, loading: false, existingNames: ['Accuracy', 'Quality'] },
  })
  await nextTick()
  const name = document.querySelector<HTMLInputElement>('[placeholder="Enter an annotation name"]')!
  const rationale = document.querySelector<HTMLInputElement>('input[name="rationale"]')!
  rationale.value = 'no'
  rationale.dispatchEvent(new Event('input'))
  byText('button', 'Add annotation').click()
  await vi.runAllTimersAsync()
  expect(view.emitted('submit')).toBeUndefined()
  for (const [input, schema] of [
    [name, SCHEMA.shape.name],
    [rationale, SCHEMA.shape.rationale],
  ] as const) {
    const error = input.closest('.lui-field')!.querySelector('[role="alert"]')!
    expect(input.getAttribute('aria-describedby')).toBe(error.id)
    expect(input.compareDocumentPosition(error) & Node.DOCUMENT_POSITION_FOLLOWING).toBeTruthy()
    expect(error.textContent).toBe(schema.safeParse(input.value).error!.issues[0]!.message)
  }
  name.value = 'ccur'
  name.dispatchEvent(new Event('input'))
  await vi.runAllTimersAsync()
  expect(
    Array.from(document.querySelectorAll('[role="option"]'), (option) => option.textContent),
  ).toEqual(['Accuracy'])
  name.value = 'New feedback'
  name.dispatchEvent(new Event('input'))
  rationale.value = ''
  rationale.dispatchEvent(new Event('input'))
  byText('button', 'False').click()
  byText('button', 'Add annotation').click()
  await vi.runAllTimersAsync()
  expect(view.emitted('submit')).toEqual([
    [
      {
        annotation_kind: AnnotationKind.FEEDBACK,
        value_type: AnnotationValueType.BOOL,
        value: false,
        name: 'New feedback',
        rationale: null,
      },
    ],
  ])
})

it('resets the value when changing expectation types and forces feedback back to boolean', async () => {
  vi.useFakeTimers()
  const form = mount(AnnotationForm, { attachTo: document.body, props: { existingNames: [] } })
  await form.get('input[name=name]').setValue('Score')
  const type = form.getComponent(LuiSelect)
  expect(type.props('disabled')).toBe(true)
  byText('button', 'Expectation').click()
  await nextTick()
  expect(type.props('disabled')).toBe(false)
  type.vm.$emit('update:modelValue', AnnotationValueType.STRING)
  await nextTick()
  await form.get('input[name=value]').setValue('answer')
  await form.trigger('submit')
  await vi.runAllTimersAsync()
  type.vm.$emit('update:modelValue', AnnotationValueType.INT)
  await nextTick()
  await form.trigger('submit')
  await vi.runAllTimersAsync()
  byText('button', 'Feedback').click()
  await nextTick()
  expect(type.props('disabled')).toBe(true)
  await form.trigger('submit')
  await vi.runAllTimersAsync()
  expect(form.emitted('submit')).toEqual([
    [expect.objectContaining({ dataType: 'string', value: 'answer' })],
    [expect.objectContaining({ dataType: 'int', value: 0 })],
    [expect.objectContaining({ dataType: 'bool', value: true })],
  ])
})

function mountEvalList(addOpen: boolean = false): VueWrapper {
  return mount(
    () => [
      h(AnnotationAddDialog, { visible: addOpen, loading: false, existingNames: [] }),
      h(AnnotationsViewList, {
        items: [annotation],
        artifactId: 'artifact',
        datasetId: 'dataset',
        type: 'eval',
        existingNames: [],
      }),
      h(LuiConfirmDialog),
      h(LuiToast),
    ],
    { attachTo: document.body, global: { plugins: [LuiServices] } },
  )
}

it('opens one lui confirmation from the eval menu and only deletes on acceptance', async () => {
  const view = mountEvalList()
  for (const action of ['Cancel', 'Delete annotation']) {
    await view.get('[aria-label="Annotation options"]').trigger('click')
    await flushPromises()
    byText('[role="menuitem"]', 'Delete').click()
    await flushPromises()
    const dialogs = document.querySelectorAll('[role="alertdialog"]')
    expect(dialogs).toHaveLength(1)
    expect(dialogs[0]!.textContent).toContain('Delete Accuracy?')
    expect(store.deleteEvalAnnotation).not.toHaveBeenCalled()
    byText('[role="alertdialog"] button', action).click()
    await flushPromises()
    expect(document.querySelector('[role="alertdialog"]')).toBeNull()
  }
  expect(store.deleteEvalAnnotation).toHaveBeenCalledExactlyOnceWith('artifact', 'dataset', 'a1')
  expect(document.body.textContent).toContain('Annotation "Accuracy" deleted successfully')
})

it('edits the selected eval even when the nonmodal add drawer is open', async () => {
  vi.useFakeTimers()
  const view = mountEvalList(true)
  await view.get('[aria-label="Annotation options"]').trigger('click')
  await flushPromises()
  byText('[role="menuitem"]', 'Edit').click()
  await flushPromises()
  const apply = byText('button', 'Apply changes') as HTMLButtonElement
  const name = apply.form!.querySelector<HTMLInputElement>('input[name="name"]')!
  expect(name.value).toBe('Accuracy')
  expect(name.disabled).toBe(true)
  apply.click()
  await vi.runAllTimersAsync()
  expect(store.updateEvalAnnotation).toHaveBeenCalledExactlyOnceWith('artifact', 'dataset', 'a1', {
    value: false,
    rationale: null,
  })
  expect(view.getComponent(AnnotationAddDialog).emitted('submit')).toBeUndefined()
})
