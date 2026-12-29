import { flushPromises, shallowMount } from '@vue/test-utils'
import { ref } from 'vue'
import { afterEach, assert, beforeEach, describe, expect, it, vi } from 'vitest'
import ModelUpload from '../ModelUpload.vue'
import ArtifactCreator from '@/components/orbits/tabs/registry/collection/artifact/ArtifactCreator.vue'
import { ArtifactTypeEnum } from '@/lib/api/artifacts/interfaces'
import { OrbitCollectionTypeEnum } from '@/lib/api/orbit-collections/interfaces'

const harness = vi.hoisted(() => ({
  upload: vi.fn(),
  loadTags: vi.fn(),
  toastAdd: vi.fn(),
  collection: { type: 'model' },
  progress: null as ReturnType<typeof ref<number | null>> | null,
}))

vi.mock('@/hooks/useArtifactUpload', () => ({
  useArtifactUpload: () => ({ upload: harness.upload, progress: harness.progress }),
}))
vi.mock('@/hooks/useArtifactsTags', () => ({
  useArtifactsTags: () => ({ loadTags: harness.loadTags, tags: ref(['suggested']) }),
}))
vi.mock('@/stores/orbits', () => ({
  useOrbitsStore: () => ({ orbitsList: [], loadOrbitsList: vi.fn() }),
}))
vi.mock('@/stores/organization', () => ({
  useOrganizationStore: () => ({ currentOrganization: { id: 'org' } }),
}))
vi.mock('@/stores/collections', () => ({
  useCollectionsStore: () => ({ currentCollection: harness.collection }),
}))
vi.mock('vue-router', () => ({
  useRouter: () => ({ push: vi.fn() }),
  useRoute: () => ({ params: { organizationId: 'org', id: 'orbit', collectionId: 'collection' } }),
}))
vi.mock('@luml/lui', async (importOriginal) => ({
  ...(await importOriginal<typeof import('@luml/lui')>()),
  useToast: () => ({ add: harness.toastAdd }),
}))

describe.each([
  { label: 'ModelUpload', component: ModelUpload, registry: false },
  { label: 'ArtifactCreator', component: ArtifactCreator, registry: true },
])('$label upload lifecycle', ({ component, registry }) => {
  let wrapper: ReturnType<typeof shallowMount>
  let resolveUpload: () => void
  let rejectUpload: (error: Error) => void

  function mountComponent() {
    return shallowMount(component, {
      props: { visible: true, modelBlob: new Blob(['model']), fileName: 'model.luml' },
      global: {
        renderStubDefaultSlot: true,
        stubs: {
          LuiField: false,
          LuiFieldError: false,
          Field: false,
          LuiDialog: {
            props: ['visible'],
            emits: ['update:visible'],
            template: '<div v-if="visible"><slot /></div>',
          },
          LuiButton: {
            props: ['type', 'loading', 'disabled'],
            template: '<button :type="type" :disabled="disabled || loading"><slot /></button>',
          },
        },
      },
    })
  }

  beforeEach(async () => {
    vi.useFakeTimers({ toFake: ['setTimeout', 'clearTimeout'] })
    harness.progress = ref(null)
    harness.collection.type = OrbitCollectionTypeEnum.model
    harness.upload.mockReset().mockImplementation(
      () =>
        new Promise<void>((resolve, reject) => {
          resolveUpload = resolve
          rejectUpload = reject
        }),
    )
    wrapper = mountComponent()
    await flushPromises()
  })

  afterEach(() => {
    wrapper.unmount()
    vi.useRealTimers()
  })

  async function fillForm() {
    wrapper.getComponent({ name: 'LuiInput' }).vm.$emit('update:modelValue', 'My model')
    wrapper.getComponent({ name: 'LuiTextarea' }).vm.$emit('update:modelValue', 'Description')
    wrapper.getComponent({ name: 'LuiTagsInput' }).vm.$emit('update:modelValue', ['tag'])
    if (registry) {
      wrapper
        .getComponent({ name: 'FileInput' })
        .vm.$emit('select-file', new File(['model'], 'model.luml'))
    } else {
      wrapper.getComponent({ name: 'LuiSelect' }).vm.$emit('update:modelValue', 'orbit')
      await flushPromises()
      wrapper
        .getComponent({ name: 'ArtifactUploadCollectionSelect' })
        .vm.$emit('update:modelValue', 'collection')
    }
    await flushPromises()
  }

  async function submit() {
    await wrapper.get('form').trigger('submit')
    await vi.advanceTimersByTimeAsync(10)
    await flushPromises()
  }

  function uploadSignal(call = 0): AbortSignal {
    return harness.upload.mock.calls[call][6]
  }

  if (!registry) {
    it('reports a tag lookup failure and still allows uploading', async () => {
      harness.loadTags.mockRejectedValueOnce(new Error('Tag lookup failed'))
      await fillForm()
      expect(harness.toastAdd).toHaveBeenCalledWith(
        expect.objectContaining({ severity: 'error', detail: 'Tag lookup failed' }),
      )
      await submit()
      expect(harness.upload).toHaveBeenCalledOnce()
    })
  }

  it('shows upload progress and prevents duplicate uploads', async () => {
    await fillForm()
    await submit()
    expect(wrapper.findComponent({ name: 'LuiProgressBar' }).exists()).toBe(true)
    assert.isNotNull(harness.progress)
    harness.progress.value = 42
    await flushPromises()
    expect(wrapper.getComponent({ name: 'LuiProgressBar' }).props('value')).toBe(42)
    expect(uploadSignal()).toBeInstanceOf(AbortSignal)
    expect(wrapper.findAll('button').map((button) => button.text())).toEqual(['Cancel'])
    await submit()
    expect(harness.upload).toHaveBeenCalledTimes(1)
  })

  it('cancels the request without displaying an error and clears the reopened form', async () => {
    await fillForm()
    await submit()
    const cancel = wrapper.findAll('button').find((button) => button.text() === 'Cancel')
    assert.isDefined(cancel)
    await cancel.trigger('click')
    expect(uploadSignal().aborted).toBe(true)
    rejectUpload(new DOMException('Aborted', 'AbortError'))
    await flushPromises()
    expect(harness.toastAdd).not.toHaveBeenCalled()
    expect(wrapper.emitted('update:visible')?.at(-1)).toEqual([false])
    await wrapper.setProps({ visible: false })
    await wrapper.setProps({ visible: true })
    expect(wrapper.getComponent({ name: 'LuiInput' }).props('modelValue')).toBe('')
    expect(wrapper.getComponent({ name: 'LuiTextarea' }).props('modelValue')).toBe('')
    expect(wrapper.getComponent({ name: 'LuiTagsInput' }).props('modelValue')).toEqual([])
    expect(wrapper.getComponent({ name: 'LuiSelect' }).props('modelValue')).toBe(
      registry ? ArtifactTypeEnum.model : null,
    )
    if (registry) expect(wrapper.getComponent({ name: 'FileInput' }).props('file')).toEqual({})
    else
      expect(
        wrapper.getComponent({ name: 'ArtifactUploadCollectionSelect' }).props('modelValue'),
      ).toBeNull()
    expect(wrapper.findComponent({ name: 'LuiProgressBar' }).exists()).toBe(false)
  })

  it('resets on an ordinary close and aborts when closed during upload', async () => {
    await fillForm()
    await wrapper.setProps({ visible: false })
    await wrapper.setProps({ visible: true })
    expect(wrapper.getComponent({ name: 'LuiInput' }).props('modelValue')).toBe('')
    expect(wrapper.getComponent({ name: 'LuiTagsInput' }).props('modelValue')).toEqual([])
    await fillForm()
    await submit()
    await wrapper.setProps({ visible: false })
    expect(uploadSignal().aborted).toBe(true)
    rejectUpload(new DOMException('Aborted', 'AbortError'))
    await flushPromises()
    expect(harness.toastAdd).not.toHaveBeenCalled()
  })

  it('reports an upload that completed after the dialog was closed', async () => {
    await fillForm()
    await submit()
    await wrapper.setProps({ visible: false })
    resolveUpload()
    await flushPromises()
    expect(harness.toastAdd).toHaveBeenCalledOnce()
    expect(harness.toastAdd).toHaveBeenCalledWith(
      expect.objectContaining({
        severity: 'success',
        detail: expect.stringContaining('My model has been added'),
      }),
    )
  })

  it('keeps a new upload active when the old cancelled upload settles', async () => {
    await fillForm()
    await submit()
    const resolveOldUpload = resolveUpload
    await wrapper.setProps({ visible: false })
    await wrapper.setProps({ visible: true })
    await fillForm()
    await submit()
    const visibleEvents = wrapper.emitted('update:visible')?.length ?? 0
    resolveOldUpload()
    await flushPromises()
    expect(harness.toastAdd).toHaveBeenCalledWith(expect.objectContaining({ severity: 'success' }))
    expect(wrapper.emitted('update:visible')?.length ?? 0).toBe(visibleEvents)
    expect(wrapper.findAll('button').map((button) => button.text())).toEqual(['Cancel'])
    expect(uploadSignal(1).aborted).toBe(false)
  })

  it('aborts when the component is removed', async () => {
    await fillForm()
    await submit()
    wrapper.unmount()
    expect(uploadSignal().aborted).toBe(true)
  })

  it('reports failures and preserves form values for retry', async () => {
    await fillForm()
    await submit()
    rejectUpload(new Error('Network failure'))
    await flushPromises()
    expect(harness.toastAdd).toHaveBeenCalledWith(expect.objectContaining({ severity: 'error' }))
    expect(wrapper.getComponent({ name: 'LuiInput' }).props('modelValue')).toBe('My model')
    await submit()
    expect(harness.upload).toHaveBeenCalledTimes(2)
  })

  it('ignores invalid submissions and resets after success', async () => {
    await submit()
    expect(harness.upload).not.toHaveBeenCalled()
    await fillForm()
    await submit()
    resolveUpload()
    await flushPromises()
    expect(harness.toastAdd).toHaveBeenCalledWith(expect.objectContaining({ severity: 'success' }))
    expect(wrapper.emitted('update:visible')?.at(-1)).toEqual([false])
    await wrapper.setProps({ visible: false })
    await wrapper.setProps({ visible: true })
    expect(wrapper.getComponent({ name: 'LuiInput' }).props('modelValue')).toBe('')
    expect(wrapper.getComponent({ name: 'LuiTagsInput' }).props('modelValue')).toEqual([])
  })

  if (registry) {
    it('never uploads the previous file after an invalid replacement', async () => {
      await fillForm()
      wrapper
        .getComponent({ name: 'FileInput' })
        .vm.$emit('select-file', new File(['invalid'], 'invalid.txt'))
      await submit()
      expect(harness.upload).not.toHaveBeenCalled()
      expect(wrapper.get('.file-field').text()).toContain('File is required.')
    })

    it.each([
      { collectionType: OrbitCollectionTypeEnum.dataset, artifactType: ArtifactTypeEnum.dataset },
      {
        collectionType: OrbitCollectionTypeEnum.experiment,
        artifactType: ArtifactTypeEnum.experiment,
      },
      { collectionType: OrbitCollectionTypeEnum.skill, artifactType: ArtifactTypeEnum.skill },
    ])(
      'restores the default type for a $collectionType collection',
      async ({ collectionType, artifactType }) => {
        harness.collection.type = collectionType
        await wrapper.setProps({ visible: false })
        await wrapper.setProps({ visible: true })
        expect(wrapper.getComponent({ name: 'LuiSelect' }).props('modelValue')).toBe(artifactType)
      },
    )

    it('takes only a .luml skill artifact in a skill collection', async () => {
      wrapper.unmount()
      harness.collection.type = OrbitCollectionTypeEnum.skill
      wrapper = mountComponent()
      expect(wrapper.getComponent({ name: 'LuiSelect' }).props('options')).toEqual([
        { label: 'Skill', value: ArtifactTypeEnum.skill, disabled: false },
      ])
      const fileInput = wrapper.getComponent({ name: 'FileInput' })
      expect(fileInput.props('acceptText')).toBe('Accepts a .luml skill artifact')

      fileInput.vm.$emit('select-file', new File(['skill'], 'feature-review.tar'))
      await flushPromises()
      expect(wrapper.getComponent({ name: 'FileInput' }).props('error')).toBe(true)

      fileInput.vm.$emit('select-file', new File(['skill'], 'feature-review.luml'))
      await flushPromises()
      expect(wrapper.getComponent({ name: 'FileInput' }).props()).toMatchObject({
        error: false,
        file: { name: 'feature-review.luml', size: 5 },
      })
    })

    it('clears file validation errors on close', async () => {
      wrapper
        .getComponent({ name: 'FileInput' })
        .vm.$emit('select-file', new File(['invalid'], 'invalid.txt'))
      await flushPromises()
      expect(wrapper.getComponent({ name: 'FileInput' }).props('error')).toBe(true)
      await wrapper.setProps({ visible: false })
      await wrapper.setProps({ visible: true })
      expect(wrapper.getComponent({ name: 'FileInput' }).props('error')).toBe(false)
    })
  }
})

it('associates the model upload Orbit label with its select', () => {
  const wrapper = shallowMount(ModelUpload, {
    props: { visible: true, modelBlob: new Blob(['model']) },
    global: {
      renderStubDefaultSlot: true,
      stubs: {
        LuiDialog: { template: '<div><slot /></div>' },
        LuiField: false,
        Field: false,
      },
    },
  })
  expect(wrapper.get('label').attributes('for')).toBe('orbit')
  expect(wrapper.getComponent({ name: 'LuiSelect' }).attributes('id')).toBe('orbit')
  wrapper.unmount()
})
