import { LuiTagsInput } from '@luml/lui'
import { enableAutoUnmount, flushPromises, mount } from '@vue/test-utils'
import { createPinia, setActivePinia } from 'pinia'
import { afterEach, beforeEach, describe, expect, it, vi } from 'vitest'
import { defineComponent, reactive } from 'vue'
import { ArtifactTypeEnum } from '@/lib/api/artifacts/interfaces'
import { useOrganizationStore } from '@/stores/organization'
import { useTracksStore } from '@/stores/tracks'
import TrackEditor from './TrackEditor.vue'
import TracksList from './TracksList.vue'

enableAutoUnmount(afterEach)
HTMLElement.prototype.scrollIntoView = vi.fn()
afterEach(() => {
  vi.useRealTimers()
})

const mocks = vi.hoisted(() => ({ updateTrack: vi.fn(), getTrack: vi.fn(), toastAdd: vi.fn() }))

const orbitStore = reactive({ getCurrentOrbitPermissions: { track: ['update'] as string[] } })
vi.mock('@/stores/orbits', () => ({ useOrbitsStore: () => orbitStore }))

vi.mock('@/lib/api', () => ({
  api: { orbitTracks: { updateTrack: mocks.updateTrack, getTrack: mocks.getTrack } },
}))
vi.mock('vue-router', () => ({
  useRoute: () => ({ params: { organizationId: 'org-1', id: 'orbit-1' } }),
}))
vi.mock('@luml/lui', async (importOriginal) => ({
  ...((await importOriginal()) as Record<string, unknown>),
  useToast: () => ({ add: mocks.toastAdd }),
  useConfirm: () => ({ require: vi.fn() }),
}))

const stages = [
  {
    id: 'stage-1',
    track_id: 'track-1',
    name: 'Review',
    is_used: true,
    created_at: '',
    updated_at: null,
  },
  {
    id: 'stage-2',
    track_id: 'track-1',
    name: 'Staging',
    is_used: false,
    created_at: '',
    updated_at: null,
  },
]
const track = {
  id: 'track-1',
  orbit_id: 'orbit-1',
  name: 'Release track',
  artifact_type: ArtifactTypeEnum.model,
  description: '',
  tags: ['some-tag'],
  stages,
  created_by: 'User',
  next_version: 1,
  total_entries: 1,
  created_at: '',
  updated_at: null,
}

function mountPanel(initialTrack = track) {
  const pinia = createPinia()
  setActivePinia(pinia)
  const store = useTracksStore()
  store.setTracksList([structuredClone(initialTrack)])
  const wrapper = mount(
    defineComponent({
      components: { TracksList, TrackEditor },
      setup: () => ({ store }),
      template: '<TracksList :list="store.tracksList" /><TrackEditor />',
    }),
    {
      attachTo: document.body,
      global: {
        plugins: [pinia],
        directives: { tooltip: {} },
        stubs: {
          LuiDialog: {
            props: ['visible'],
            template: '<div v-if="visible"><slot /><slot name="footer" /></div>',
          },
          LuiVirtualList: {
            props: ['items'],
            template:
              '<div><slot v-for="item in items" name="item" :item="item" /><slot name="content" :items="items" /></div>',
          },
          UiRichCard: {
            emits: ['edit-click'],
            template: '<button class="edit-track" @click="$emit(\'edit-click\')">Edit</button>',
          },
        },
      },
    },
  )
  return { wrapper, store }
}

async function openPanel(wrapper: ReturnType<typeof mountPanel>['wrapper']) {
  await wrapper.get('.edit-track').trigger('click')
  await vi.runAllTimersAsync()
  await flushPromises()
}

describe('TrackEditor stages', () => {
  beforeEach(() => {
    vi.useFakeTimers({ toFake: ['setTimeout', 'clearTimeout'] })
    orbitStore.getCurrentOrbitPermissions = { track: ['update'] }
    mocks.updateTrack.mockReset().mockResolvedValue(track)
    mocks.getTrack.mockReset()
    mocks.toastAdd.mockReset()
  })

  it('displays the configured stages instead of defaults or track tags', async () => {
    const { wrapper } = mountPanel()
    await openPanel(wrapper)

    expect(wrapper.findAll('.chip').map((chip) => chip.text())).toEqual(['Review', 'Staging'])
    expect(wrapper.get('input[role="combobox"]').attributes('disabled')).toBeUndefined()
  })

  it('saves added and removed stages with existing IDs and displays the saved stages on reopen', async () => {
    const { wrapper, store } = mountPanel()
    await openPanel(wrapper)
    await wrapper.findAll('[aria-label^="Remove "]')[1].trigger('click')
    const input = wrapper.get('input[role="combobox"]')
    await input.trigger('click')
    await input.setValue('Canary')
    await vi.runAllTimersAsync()
    await flushPromises()
    await vi.waitFor(() => {
      const options = document.querySelectorAll<HTMLElement>('[role="option"]')
      const canary = Array.from(options).find((option) => option.textContent?.trim() === 'Canary')
      expect(canary).toBeDefined()
      canary?.click()
    })
    await vi.runAllTimersAsync()
    await flushPromises()
    const savedStages = [stages[0], { ...stages[1], id: 'stage-3', name: 'Canary' }]
    mocks.updateTrack.mockResolvedValue({ ...track, stages: savedStages })

    await wrapper.get('form').trigger('submit')
    await vi.runAllTimersAsync()
    await flushPromises()

    expect(mocks.updateTrack).toHaveBeenCalledExactlyOnceWith('org-1', 'orbit-1', 'track-1', {
      name: 'Release track',
      description: '',
      stages: [{ id: 'stage-1', name: 'Review' }, { name: 'Canary' }],
      expected_stage_ids: ['stage-1', 'stage-2'],
    })
    expect(store.editorVisible).toBe(false)
    expect(store.tracksList[0].stages).toEqual(savedStages)
    await openPanel(wrapper)
    expect(wrapper.findAll('.chip').map((chip) => chip.text())).toEqual(['Review', 'Canary'])
  })

  it('prevents removing stages linked to artifacts without locking unused stages', async () => {
    const { wrapper, store } = mountPanel()
    await openPanel(wrapper)
    await wrapper.findAll('[aria-label^="Remove "]')[0].trigger('click')
    expect(wrapper.findAll('.chip').map((chip) => chip.text())).toEqual(['Review', 'Staging'])
    await wrapper.findAll('[aria-label^="Remove "]')[1].trigger('click')
    expect(wrapper.findAll('.chip').map((chip) => chip.text())).toEqual(['Review'])
    expect(store.tracksList[0].stages).toEqual(stages)
  })

  it('allows Backspace to remove unused stages and retains linked stages when saving', async () => {
    const { wrapper } = mountPanel()
    await openPanel(wrapper)
    const input = wrapper.get('input[role="combobox"]')
    await input.trigger('keydown', { key: 'Backspace', code: 'Backspace' })
    expect(wrapper.findAll('.chip').map((chip) => chip.text())).toEqual(['Review'])
    await input.trigger('keydown', { key: 'Backspace', code: 'Backspace' })
    await input.trigger('keydown', { key: 'Backspace', code: 'Backspace' })
    expect(wrapper.findAll('.chip').map((chip) => chip.text())).toEqual(['Review'])

    await wrapper.get('form').trigger('submit')
    await vi.runAllTimersAsync()
    await flushPromises()

    expect(mocks.updateTrack).toHaveBeenCalledExactlyOnceWith('org-1', 'orbit-1', 'track-1', {
      name: 'Release track',
      description: '',
      stages: [{ id: 'stage-1', name: 'Review' }],
      expected_stage_ids: ['stage-1', 'stage-2'],
    })
  })

  it('protects linked stages selected with arrow keys while allowing unused stages to be removed', async () => {
    const { wrapper } = mountPanel()
    await openPanel(wrapper)
    const input = wrapper.get('input[role="combobox"]')
    await input.trigger('focus')
    await input.trigger('keydown', { key: 'ArrowLeft', code: 'ArrowLeft' })
    const [linked, unused] = wrapper.findAll('.chip')
    expect(document.activeElement).toBe(unused.element)
    await unused.trigger('keydown', { key: 'ArrowLeft' })
    expect(document.activeElement).toBe(linked.element)
    await linked.trigger('keydown', { key: 'Backspace' })
    expect(wrapper.findAll('.chip').map((chip) => chip.text())).toEqual(['Review', 'Staging'])

    await linked.trigger('keydown', { key: 'ArrowRight' })
    expect(document.activeElement).toBe(unused.element)
    await unused.trigger('keydown', { key: 'Backspace' })
    expect(wrapper.findAll('.chip').map((chip) => chip.text())).toEqual(['Review'])
  })

  it('allows Backspace to edit stage input text when the last selected stage is linked', async () => {
    const { wrapper } = mountPanel()
    await openPanel(wrapper)
    await wrapper.findAll('[aria-label^="Remove "]')[1].trigger('click')
    const input = wrapper.get('input[role="combobox"]')
    await input.setValue('Canary')
    const event = new KeyboardEvent('keydown', {
      key: 'Backspace',
      code: 'Backspace',
      bubbles: true,
      cancelable: true,
    })
    input.element.dispatchEvent(event)

    expect(event.defaultPrevented).toBe(false)
    expect(wrapper.findAll('.chip').map((chip) => chip.text())).toEqual(['Review'])
  })

  it('saves metadata changes without sending or fetching stages', async () => {
    const { wrapper } = mountPanel()
    await openPanel(wrapper)
    await wrapper.get('#description').setValue('New description')

    await wrapper.get('form').trigger('submit')
    await vi.runAllTimersAsync()
    await flushPromises()

    expect(mocks.updateTrack).toHaveBeenCalledExactlyOnceWith('org-1', 'orbit-1', 'track-1', {
      name: 'Release track',
      description: 'New description',
    })
  })

  it('reloads the current stages when they were changed by someone else', async () => {
    const { wrapper, store } = mountPanel()
    await openPanel(wrapper)
    await wrapper.findAll('[aria-label^="Remove "]')[1].trigger('click')
    const currentStages = [stages[0], { ...stages[1], id: 'stage-9', name: 'Hotfix' }]
    mocks.updateTrack.mockRejectedValue({
      response: {
        status: 409,
        data: { detail: 'Track stages were changed by someone else.' },
      },
    })
    mocks.getTrack.mockResolvedValue({ ...track, stages: currentStages })

    await wrapper.get('form').trigger('submit')
    await vi.runAllTimersAsync()
    await flushPromises()

    expect(mocks.getTrack).toHaveBeenCalledExactlyOnceWith('org-1', 'orbit-1', 'track-1')
    expect(store.editorVisible).toBe(true)
    expect(store.tracksList[0].stages).toEqual(currentStages)
    expect(wrapper.findAll('.chip').map((chip) => chip.text())).toEqual(['Review', 'Hotfix'])
    expect(wrapper.getComponent(LuiTagsInput).props('modelValue')).toEqual(['Review', 'Hotfix'])
    expect(mocks.toastAdd).toHaveBeenCalledWith(
      expect.objectContaining({
        severity: 'error',
        detail: 'Track stages were changed by someone else.',
      }),
    )

    mocks.updateTrack.mockReset().mockResolvedValue(track)
    await wrapper.findAll('[aria-label^="Remove "]')[1].trigger('click')
    await wrapper.get('form').trigger('submit')
    await vi.runAllTimersAsync()
    await flushPromises()

    expect(mocks.updateTrack).toHaveBeenCalledExactlyOnceWith('org-1', 'orbit-1', 'track-1', {
      name: 'Release track',
      description: '',
      stages: [{ id: 'stage-1', name: 'Review' }],
      expected_stage_ids: ['stage-1', 'stage-9'],
    })
  })

  it('saves metadata of a track without stages', async () => {
    const { wrapper } = mountPanel({ ...track, stages: [] })
    await openPanel(wrapper)
    await wrapper.get('#name').setValue('Renamed track')

    await wrapper.get('form').trigger('submit')
    await vi.runAllTimersAsync()
    await flushPromises()

    expect(mocks.updateTrack).toHaveBeenCalledExactlyOnceWith('org-1', 'orbit-1', 'track-1', {
      name: 'Renamed track',
      description: '',
    })
  })

  it('shows a validation message when every stage is removed', async () => {
    const { wrapper } = mountPanel({ ...track, stages: [stages[1]] })
    await openPanel(wrapper)
    await wrapper.get('[aria-label^="Remove "]').trigger('click')

    await wrapper.get('form').trigger('submit')
    await vi.runAllTimersAsync()
    await flushPromises()

    expect(mocks.updateTrack).not.toHaveBeenCalled()
    expect(wrapper.text()).toContain('At least one stage is required')
  })

  it.each([{ names: [] }, { names: [''] }, { names: ['s'.repeat(101)] }])(
    'rejects invalid stages $names',
    async ({ names }) => {
      const { wrapper } = mountPanel()
      await openPanel(wrapper)
      wrapper.getComponent(LuiTagsInput).vm.$emit('update:modelValue', names)
      await wrapper.get('form').trigger('submit')
      await vi.runAllTimersAsync()
      await flushPromises()

      expect(mocks.updateTrack).not.toHaveBeenCalled()
    },
  )

  it('keeps unsaved stages available for retry when saving fails', async () => {
    const { wrapper, store } = mountPanel()
    await openPanel(wrapper)
    await wrapper.findAll('[aria-label^="Remove "]')[1].trigger('click')
    mocks.updateTrack.mockRejectedValue(new Error('Could not save stages'))
    await wrapper.get('form').trigger('submit')
    await vi.runAllTimersAsync()
    await flushPromises()

    expect(store.editorVisible).toBe(true)
    expect(store.tracksList[0].stages).toEqual(stages)
    expect(wrapper.findAll('.chip').map((chip) => chip.text())).toEqual(['Review'])
    expect(wrapper.get('button[type="submit"]').attributes('disabled')).toBeUndefined()
    expect(mocks.toastAdd).toHaveBeenCalledWith(
      expect.objectContaining({ severity: 'error', detail: 'Could not save stages' }),
    )
  })

  it('offers track deletion only with track:delete', async () => {
    const { wrapper } = mountPanel()
    await openPanel(wrapper)
    const labels = () => wrapper.findAll('button').map((button) => button.text())
    expect(labels()).toContain('Save changes')
    expect(labels()).not.toContain('Delete track')

    orbitStore.getCurrentOrbitPermissions = { track: ['update', 'delete'] }
    await vi.runAllTimersAsync()
    await flushPromises()
    expect(labels()).toContain('Delete track')
  })
})

describe('TrackEditor in a read-only organization', () => {
  const REASON = 'The organization is read-only'

  beforeEach(() => {
    vi.useFakeTimers({ toFake: ['setTimeout', 'clearTimeout'] })
    vi.stubGlobal('matchMedia', () => ({
      matches: false,
      addEventListener: vi.fn(),
      removeEventListener: vi.fn(),
    }))
    orbitStore.getCurrentOrbitPermissions = { track: ['update'] }
    mocks.updateTrack.mockReset().mockResolvedValue(track)
    mocks.toastAdd.mockReset()
  })

  async function openReadOnly() {
    const panel = mountPanel()
    const organizationStore = useOrganizationStore()
    organizationStore.setCurrentOrganizationId('org-1')
    organizationStore.setReadOnly('org-1', REASON)
    await openPanel(panel.wrapper)
    return panel
  }

  function saveButton(wrapper: ReturnType<typeof mountPanel>['wrapper']) {
    return wrapper.get('button[form="track-edit-form"]')
  }

  it('saves edits and removed stages', async () => {
    const { wrapper } = await openReadOnly()
    await wrapper.findAll('[aria-label^="Remove "]')[1].trigger('click')
    await wrapper.get('#description').setValue('New description')

    expect(saveButton(wrapper).attributes()).not.toHaveProperty('disabled')
    expect(document.querySelector('[role="tooltip"]')).toBeNull()

    await wrapper.get('form').trigger('submit')
    await vi.runAllTimersAsync()
    await flushPromises()

    expect(mocks.updateTrack).toHaveBeenCalledExactlyOnceWith('org-1', 'orbit-1', 'track-1', {
      name: 'Release track',
      description: 'New description',
      stages: [{ id: 'stage-1', name: 'Review' }],
      expected_stage_ids: ['stage-1', 'stage-2'],
    })
  })

  it('disables saving with the reason while a new stage is added', async () => {
    const { wrapper } = await openReadOnly()
    wrapper
      .getComponent(LuiTagsInput)
      .vm.$emit('update:modelValue', ['Review', 'Staging', 'Canary'])
    await vi.runAllTimersAsync()
    await flushPromises()

    expect(saveButton(wrapper).attributes()).toHaveProperty('disabled')
    saveButton(wrapper).element.dispatchEvent(new Event('pointermove'))
    await vi.runAllTimersAsync()
    expect(document.querySelector('[role="tooltip"]')?.textContent).toBe(REASON)

    await wrapper.get('form').trigger('submit')
    await vi.runAllTimersAsync()
    await flushPromises()
    expect(mocks.updateTrack).not.toHaveBeenCalled()

    await wrapper.findAll('[aria-label^="Remove "]')[2].trigger('click')

    expect(saveButton(wrapper).attributes()).not.toHaveProperty('disabled')
    expect(document.querySelector('[role="tooltip"]')).toBeNull()
  })
})
