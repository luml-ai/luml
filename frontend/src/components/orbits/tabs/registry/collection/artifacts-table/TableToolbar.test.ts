import { flushPromises, shallowMount } from '@vue/test-utils'
import { afterEach, describe, expect, it, vi } from 'vitest'
import type { ArtifactListed } from '@/lib/api/artifacts/interfaces'
import TableToolbar from './TableToolbar.vue'

const mocks = vi.hoisted(() => ({ toast: vi.fn(), downloadArtifact: vi.fn() }))
const organization = vi.hoisted(() => ({ readOnlyReason: null as string | null }))
const orbits = vi.hoisted(() => ({
  getCurrentOrbitPermissions: undefined as { artifact: string[] } | undefined,
}))

vi.mock('@/stores/organization', () => ({ useOrganizationStore: () => organization }))
vi.mock('@/stores/orbits', () => ({ useOrbitsStore: () => orbits }))
const collections = vi.hoisted(() => ({ currentCollection: { type: 'model' } }))

vi.mock('@/stores/collections', () => ({ useCollectionsStore: () => collections }))
vi.mock('@/stores/artifacts', () => ({
  useArtifactsStore: () => ({ downloadArtifact: mocks.downloadArtifact }),
}))
vi.mock('vue-router', () => ({ useRouter: () => ({ push: vi.fn() }) }))
vi.mock('@luml/lui', async (importOriginal) => ({
  ...(await importOriginal<typeof import('@luml/lui')>()),
  useConfirm: () => ({ require: vi.fn() }),
  useToast: () => ({ add: mocks.toast }),
}))

afterEach(() => {
  collections.currentCollection.type = 'model'
})

describe('toolbar of a skill collection', () => {
  function mountIn(type: string) {
    collections.currentCollection.type = type
    return shallowMount(TableToolbar, {
      props: { selectedArtifacts: [], metrics: [] },
      global: { directives: { tooltip: () => {} } },
    })
  }

  it('has no Compare, no Deploy and no metrics select', () => {
    const wrapper = mountIn('skill')
    expect(wrapper.find('[aria-label="Compare"]').exists()).toBe(false)
    expect(wrapper.findComponent({ name: 'MetricsSelect' }).exists()).toBe(false)
    expect(wrapper.html()).not.toContain('Deploy')
    wrapper.unmount()
  })

  it('keeps Compare and the metrics select in a model collection', () => {
    const wrapper = mountIn('model')
    expect(wrapper.find('[aria-label="Compare"]').exists()).toBe(true)
    expect(wrapper.findComponent({ name: 'MetricsSelect' }).exists()).toBe(true)
    wrapper.unmount()
  })
})

describe('artifact comparison selection', () => {
  it.each([
    [[], true],
    [[{ status: 'uploaded', has_experiment_snapshot: true }], true],
    [
      [
        { status: 'uploaded', has_experiment_snapshot: true },
        { status: 'uploaded', has_experiment_snapshot: true },
      ],
      false,
    ],
    [
      [
        { status: 'uploaded', has_experiment_snapshot: true },
        { status: 'uploaded', has_experiment_snapshot: false },
      ],
      true,
    ],
    [
      [
        { status: 'uploaded', has_experiment_snapshot: true },
        { status: 'pending_upload', has_experiment_snapshot: true },
      ],
      true,
    ],
    [[{ status: 'uploaded' }, { status: 'uploaded', has_experiment_snapshot: true }], true],
  ])('sets compare disabled=%s for selection %s', (selection, disabled) => {
    const wrapper = shallowMount(TableToolbar, {
      props: { selectedArtifacts: selection as ArtifactListed[], metrics: [] },
      global: {
        directives: { tooltip: () => {} },
        stubs: {
          LuiButton: {
            props: ['disabled'],
            template: '<button :disabled="disabled"><slot /></button>',
          },
        },
      },
    })
    const compare = wrapper.find('[aria-label="Compare"]')
    expect(compare.exists()).toBe(true)
    expect(compare.attributes('disabled') !== undefined).toBe(disabled)
    wrapper.unmount()
  })
})

describe('artifact download', () => {
  it('reports a failed download as a download error', async () => {
    mocks.downloadArtifact.mockRejectedValueOnce(new Error('Failed to download artifact'))
    const wrapper = shallowMount(TableToolbar, {
      props: {
        selectedArtifacts: [
          { id: 'a1', file_name: 'model.fnnx', status: 'uploaded' },
        ] as ArtifactListed[],
        metrics: [],
      },
      global: {
        directives: { tooltip: () => {} },
        stubs: {
          LuiButton: {
            emits: ['click'],
            template: '<button @click="$emit(\'click\')"></button>',
          },
        },
      },
    })
    await wrapper.get('[aria-label="Download"]').trigger('click')
    await flushPromises()

    expect(mocks.downloadArtifact).toHaveBeenCalledExactlyOnceWith('a1', 'model.fnnx')
    expect(mocks.toast).toHaveBeenCalledExactlyOnceWith(
      expect.objectContaining({ severity: 'error', detail: 'Failed to download artifact' }),
    )
    expect(wrapper.emitted('clearSelectedArtifacts')).toHaveLength(1)
    wrapper.unmount()
  })
})

describe('read-only organization', () => {
  afterEach(() => {
    organization.readOnlyReason = null
    orbits.getCurrentOrbitPermissions = undefined
  })

  function mountToolbar() {
    orbits.getCurrentOrbitPermissions = { artifact: ['delete', 'update'] }
    return shallowMount(TableToolbar, {
      props: {
        selectedArtifacts: [{ id: 'a1', status: 'uploaded', type: 'model' }] as ArtifactListed[],
        metrics: [],
      },
      global: {
        directives: {
          tooltip: (el: HTMLElement, binding: { value: string | null }) => {
            if (binding.value) el.setAttribute('data-tooltip', binding.value)
          },
        },
        stubs: {
          LuiButton: {
            props: ['disabled'],
            template: '<button :disabled="disabled"><slot /></button>',
          },
        },
      },
    })
  }

  it('disables deploying with the reason and keeps deletion', () => {
    organization.readOnlyReason = 'The organization is read-only'
    const wrapper = mountToolbar()

    const deploy = wrapper.get('[data-tooltip="The organization is read-only"]')
    expect(deploy.attributes()).toHaveProperty('disabled')
    expect(wrapper.get('[aria-label="Delete"]').attributes()).not.toHaveProperty('disabled')
    expect(wrapper.get('[data-tooltip="Settings"]').attributes()).not.toHaveProperty('disabled')
    wrapper.unmount()
  })

  it('keeps deploying available when the organization is not read-only', () => {
    const wrapper = mountToolbar()

    expect(wrapper.get('[data-tooltip="Deploy"]').attributes()).not.toHaveProperty('disabled')
    wrapper.unmount()
  })
})
