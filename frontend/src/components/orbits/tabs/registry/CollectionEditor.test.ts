import { flushPromises, mount } from '@vue/test-utils'
import { afterEach, beforeEach, describe, expect, it, vi } from 'vitest'
import {
  OrbitCollectionTypeEnum,
  type OrbitCollection,
} from '@/lib/api/orbit-collections/interfaces'
import CollectionEditor from './CollectionEditor.vue'

const mocks = vi.hoisted(() => ({
  updateCollection: vi.fn(),
  deleteCollection: vi.fn(),
  toastAdd: vi.fn(),
}))

const organization = vi.hoisted(() => ({ readOnlyReason: null as string | null }))
const orbits = vi.hoisted(() => ({
  getCurrentOrbitPermissions: undefined as { collection: string[] } | undefined,
}))

vi.mock('@/stores/organization', () => ({ useOrganizationStore: () => organization }))
vi.mock('@/stores/collections', () => ({
  useCollectionsStore: () => ({
    collectionsList: [],
    updateCollection: mocks.updateCollection,
    deleteCollection: mocks.deleteCollection,
  }),
}))

vi.mock('@/stores/orbits', () => ({ useOrbitsStore: () => orbits }))

vi.mock('primevue', async (importOriginal) => {
  const actual = (await importOriginal()) as Record<string, unknown>
  return {
    ...actual,
    useToast: () => ({ add: mocks.toastAdd }),
    useConfirm: () => ({ require: vi.fn() }),
  }
})

const collection: OrbitCollection = {
  id: 'collection-1',
  orbit_id: 'orbit-1',
  name: 'Models',
  description: 'a'.repeat(1500),
  type: OrbitCollectionTypeEnum.model,
  tags: [],
  total_artifacts: 0,
  created_at: new Date(),
  updated_at: new Date(),
}

function mountEditor() {
  return mount(CollectionEditor, {
    props: { data: collection, visible: true },
    global: {
      stubs: {
        UiDialogRight: { template: '<div><slot /></div>' },
        Form: {
          template: '<form @submit.prevent="$emit(\'submit\', { valid: true })"><slot /></form>',
        },
        InputText: true,
        Textarea: true,
        AutoComplete: true,
      },
    },
  })
}

describe('CollectionEditor', () => {
  beforeEach(() => {
    mocks.updateCollection.mockRejectedValue({
      message: 'Request failed with status code 422',
      response: {
        status: 422,
        data: {
          detail: [
            {
              type: 'string_too_long',
              loc: ['body', 'description'],
              msg: 'String should have at most 1000 characters',
              input: 'a'.repeat(1500),
              ctx: { max_length: 1000 },
            },
          ],
        },
      },
    })
  })

  it('shows the validation reason when an update fails', async () => {
    const wrapper = mountEditor()

    await wrapper.get('form').trigger('submit')
    await flushPromises()

    expect(mocks.updateCollection).toHaveBeenCalledWith('collection-1', {
      name: 'Models',
      description: 'a'.repeat(1500),
      tags: [],
    })
    expect(mocks.toastAdd).toHaveBeenCalledWith({
      severity: 'error',
      summary: 'Error',
      detail: 'description should have at most 1000 characters',
      life: 3000,
    })
  })
})

describe('CollectionEditor in a read-only organization', () => {
  afterEach(() => {
    organization.readOnlyReason = null
    orbits.getCurrentOrbitPermissions = undefined
  })

  function mountWithFooter() {
    orbits.getCurrentOrbitPermissions = { collection: ['delete'] }
    return mount(CollectionEditor, {
      props: { data: collection, visible: true },
      global: {
        directives: {
          tooltip: (el: HTMLElement, binding: { value: string | null }) => {
            if (binding.value) el.setAttribute('data-tooltip', binding.value)
          },
        },
        stubs: {
          Dialog: { template: '<div><slot /><slot name="footer" /></div>' },
          Button: {
            props: ['label', 'disabled'],
            template: '<button :disabled="disabled">{{ label }}</button>',
          },
          InputText: true,
          Textarea: true,
          AutoComplete: true,
        },
      },
    })
  }

  function button(wrapper: ReturnType<typeof mount>, label: string) {
    const found = wrapper.findAll('button').find((item) => item.text() === label)
    if (!found) throw new Error(`No button ${label}`)
    return found
  }

  it('disables saving with the reason and keeps deletion', () => {
    organization.readOnlyReason = 'The organization is read-only'
    const wrapper = mountWithFooter()

    const save = button(wrapper, 'Save changes')
    expect(save.attributes()).toHaveProperty('disabled')
    expect(save.attributes('data-tooltip')).toBe('The organization is read-only')
    expect(button(wrapper, 'Delete collection').attributes()).not.toHaveProperty('disabled')
  })

  it('keeps saving available when the organization is not read-only', () => {
    const save = button(mountWithFooter(), 'Save changes')

    expect(save.attributes()).not.toHaveProperty('disabled')
    expect(save.attributes('data-tooltip')).toBeUndefined()
  })
})
