import { mount } from '@vue/test-utils'
import { afterEach, describe, expect, it, vi } from 'vitest'
import OverviewView from '../OverviewView.vue'

const harness = vi.hoisted(() => ({ toastAdd: vi.fn() }))

vi.mock('@/store/experiment', () => ({
  useExperimentStore: () => ({
    experiment: {
      id: '01a2318500000000000000000000609a',
      status: 'completed',
      created_at: '2026-12-01T12:00:00Z',
      tags: [],
      models: [],
      group_id: 'group-1',
    },
  }),
}))
vi.mock('primevue', () => ({
  useToast: () => ({ add: harness.toastAdd }),
  Card: { template: '<div><slot name="content" /></div>' },
  Tag: { template: '<span><slot /></span>' },
}))
vi.mock('@/components/upload/UploadButton.vue', () => ({ default: { render: () => null } }))
vi.mock('@/table-cards/ParametersCard.vue', () => ({ default: { render: () => null } }))
vi.mock('@/table-cards/MetricsCard.vue', () => ({ default: { render: () => null } }))
vi.mock('@/table-cards/ModelsCard.vue', () => ({ default: { render: () => null } }))

describe('OverviewView experiment ID', () => {
  afterEach(() => {
    vi.unstubAllGlobals()
  })

  it('copies the full ID from a labelled button', async () => {
    const writeText = vi.fn().mockResolvedValue(undefined)
    vi.stubGlobal('navigator', { clipboard: { writeText } })
    const wrapper = mount(OverviewView)

    const button = wrapper.get('button[aria-label="Copy experiment ID"]')
    expect(button.attributes('type')).toBe('button')
    await button.trigger('click')

    expect(writeText).toHaveBeenCalledExactlyOnceWith('01a2318500000000000000000000609a')
    expect(harness.toastAdd).toHaveBeenCalledOnce()
  })
})
