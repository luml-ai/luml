import { afterEach, describe, expect, it, vi } from 'vitest'
import { DOMWrapper, flushPromises, mount } from '@vue/test-utils'
import { LuiConfirmDialog, useConfirm } from '@luml/lui'
import { Zap } from '@lucide/vue'
import UiDeleteConfirmation from '@/components/ui/UiDeleteConfirmation.vue'
import CardWithDialog from '@/components/card-with-dialog/CardWithDialog.vue'
import { deleteGroupConfirmOptions, discardChangesConfirmOptions } from '@/confirm/confirm'

afterEach(() => {
  document.body.innerHTML = ''
})

describe('Flow confirmations', () => {
  it('requires a fresh typed confirmation for each deletion and keeps other requests separate', async () => {
    let confirmation!: ReturnType<typeof useConfirm>
    const wrapper = mount(
      {
        components: { LuiConfirmDialog, UiDeleteConfirmation },
        template: '<LuiConfirmDialog /><UiDeleteConfirmation />',
        setup() {
          confirmation = useConfirm()
        },
      },
      { attachTo: document.body },
    )
    const body = new DOMWrapper(document.body)
    const accept = vi.fn()
    const open = async (): Promise<void> => {
      confirmation.require(deleteGroupConfirmOptions(accept))
      await flushPromises()
      expect(body.findAll('[role=alertdialog]')).toHaveLength(1)
      expect(body.text()).toContain('Delete group?')
    }
    const deleteButton = () =>
      body.findAll('button').find((button) => button.text() === 'delete group')!
    await open()
    await body.get('input').setValue('Delete')
    expect(deleteButton().element.disabled).toBe(true)
    await body.get('input').setValue('delete')
    await body.get('[aria-label=Close]').trigger('click')
    await flushPromises()
    expect(accept).not.toHaveBeenCalled()
    await open()
    expect(deleteButton().element.disabled).toBe(true)
    await body.get('input').setValue('delete')
    await deleteButton().trigger('click')
    await flushPromises()
    expect(accept).toHaveBeenCalledTimes(1)
    expect(body.find('[role=alertdialog]').exists()).toBe(false)
    const answer = vi.fn()
    confirmation.require(discardChangesConfirmOptions(answer))
    await flushPromises()
    expect(body.findAll('[role=alertdialog]')).toHaveLength(1)
    expect(body.find('input').exists()).toBe(false)
    await body.get('[aria-label=Close]').trigger('click')
    expect(answer).toHaveBeenCalledExactlyOnceWith(false)
    wrapper.unmount()
  })
})

it('opens help in a dialog with sanitized Markdown', async () => {
  const wrapper = mount(CardWithDialog, {
    props: {
      icon: Zap,
      title: 'Help',
      description: 'Guide',
      content: '# Getting started\n\n<img src="x" onerror="alert(1)">',
    },
    attachTo: document.body,
  })
  expect(document.querySelector('[role=dialog]')).toBeNull()
  await wrapper.get('button').trigger('click')
  await vi.waitFor(() =>
    expect(document.querySelector('[role=dialog] h1')?.textContent).toBe('Getting started'),
  )
  expect(document.querySelector('[onerror]')).toBeNull()
  wrapper.unmount()
})
