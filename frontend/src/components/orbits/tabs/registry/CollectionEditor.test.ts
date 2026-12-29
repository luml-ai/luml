import { flushPromises, mount } from '@vue/test-utils'
import { afterEach, beforeEach, describe, expect, it, vi } from 'vitest'
import {
  OrbitCollectionTypeEnum,
  type OrbitCollection,
} from '@/lib/api/orbit-collections/interfaces'
import UiDialogRight from '@/components/ui/dialogs/UiDialogRight.vue'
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

vi.mock('@luml/lui', async (importOriginal) => {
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
  description: 'Description',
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
        UiDialogRight: { props: ['footerActions'], template: '<div><slot /></div>' },
        LuiInput: true,
        LuiTextarea: true,
        LuiTagsInput: true,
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
    await vi.waitFor(() => expect(mocks.toastAdd).toHaveBeenCalledOnce())
    await flushPromises()

    expect(mocks.updateCollection).toHaveBeenCalledWith('collection-1', {
      name: 'Models',
      description: 'Description',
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

  it.each(['The organization is read-only', null])(
    'keeps saving and deletion available when readOnlyReason is %s',
    (reason) => {
      organization.readOnlyReason = reason
      orbits.getCurrentOrbitPermissions = { collection: ['delete'] }
      const wrapper = mountEditor()
      const actions = wrapper.getComponent(UiDialogRight).props('footerActions')

      expect(actions?.rightButton?.props).toMatchObject({ label: 'Save changes', disabled: false })
      expect(actions?.rightButton?.tooltip).toBeFalsy()
      expect(actions?.leftButton?.props.label).toBe('Delete collection')
      expect(actions?.leftButton?.props.disabled).toBeFalsy()
      wrapper.unmount()
    },
  )
})
