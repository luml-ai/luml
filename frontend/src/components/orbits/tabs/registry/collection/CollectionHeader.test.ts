import { mount } from '@vue/test-utils'
import { afterEach, describe, expect, it, vi } from 'vitest'
import CollectionHeader from './CollectionHeader.vue'

const organization = vi.hoisted(() => ({ readOnlyReason: null as string | null }))

vi.mock('@/stores/organization', () => ({ useOrganizationStore: () => organization }))

function mountHeader() {
  return mount(CollectionHeader, {
    props: { title: 'Models', id: 'collection-1', description: '', addAvailable: true },
    global: {
      directives: {
        tooltip: (el: HTMLElement, binding: { value: string | null }) => {
          if (binding.value) el.setAttribute('data-tooltip', binding.value)
        },
      },
      stubs: {
        UiId: true,
        Dialog: true,
        Button: {
          props: ['disabled'],
          emits: ['click'],
          template: '<button :disabled="disabled" @click="$emit(\'click\')"><slot /></button>',
        },
      },
    },
  })
}

describe('CollectionHeader', () => {
  afterEach(() => {
    organization.readOnlyReason = null
  })

  it('disables adding an artifact with the reason in a read-only organization', () => {
    organization.readOnlyReason = 'The organization is read-only'
    const add = mountHeader().get('button')

    expect(add.attributes()).toHaveProperty('disabled')
    expect(add.attributes('data-tooltip')).toBe('The organization is read-only')
  })

  it('adds an artifact when the organization is not read-only', async () => {
    const wrapper = mountHeader()
    const add = wrapper.get('button')

    await add.trigger('click')

    expect(add.attributes()).not.toHaveProperty('disabled')
    expect(add.attributes('data-tooltip')).toBeUndefined()
    expect(wrapper.emitted('add')).toHaveLength(1)
  })
})
