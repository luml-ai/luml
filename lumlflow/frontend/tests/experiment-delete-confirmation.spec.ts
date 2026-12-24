import { describe, expect, it, vi } from 'vitest'
import type { ConfirmationOptions } from 'primevue/confirmationoptions'

import { deleteExperimentConfirmOptions } from '@/confirm/confirm'
import { useDeleteExperiments } from '@/hooks/useDeleteExperiments'
import type { Experiment } from '@/store/experiments/experiments.interface'

const { getReruns, confirm, deleteExperiments } = vi.hoisted(() => ({
  getReruns: vi.fn(),
  confirm: vi.fn<(options: ConfirmationOptions) => void>(),
  deleteExperiments: vi.fn().mockResolvedValue(undefined),
}))

vi.mock('@/api/api.service', () => ({ apiService: { getReruns } }))
vi.mock('@/store/experiments', () => ({ useExperimentsStore: () => ({ deleteExperiments }) }))
vi.mock('primevue', () => ({
  useConfirm: () => ({ require: confirm }),
  useToast: () => ({ add: vi.fn() }),
}))

function experiment(metadata: Record<string, unknown>): Experiment {
  return {
    id: 'experiment-1',
    name: 'evaluate',
    created_at: '2026-08-29T00:00:00Z',
    tags: ['main', 'evaluate'],
    models: null,
    duration: 1,
    description: '',
    static_params: null,
    dynamic_params: null,
    status: 'completed',
    source: null,
    group_name: 'churn',
    group_id: 'group-1',
    metadata,
  }
}

describe('experiment deletion confirmation', () => {
  it('fetches both re-runs and names them before deleting only their parent', async () => {
    const parent = { ...experiment({}), name: 'tts-ft-v2' }
    const reruns = [
      { id: 'first', name: 'Decoder', step: 750, group_id: 'investigation' },
      { id: 'second', name: 'Projection', step: 750, group_id: 'investigation' },
    ]
    getReruns.mockImplementation(async (id: string) => (id === parent.id ? reruns : []))

    const requestDeletion = useDeleteExperiments()
    await requestDeletion([parent])

    expect(confirm).toHaveBeenCalledOnce()
    const [options] = confirm.mock.calls[0]!
    expect(options.message).toContain('2 re-runs (Decoder, Projection)')
    expect(deleteExperiments).not.toHaveBeenCalled()
    await options.accept!()
    expect(deleteExperiments).toHaveBeenCalledExactlyOnceWith([parent.id])
  })

  it('names the surviving re-runs and explains what they retain', () => {
    const runs = [
      { id: 'first', name: 'First' },
      { id: 'second', name: 'Second' },
      { id: 'third', name: 'Third' },
    ]
    const selected = [experiment({}), { ...experiment({}), ...runs[0]! }]
    const { message } = deleteExperimentConfirmOptions(vi.fn(), selected, runs)
    expect(message).toContain('2 re-runs (Second, Third)')
    expect(message).toContain('keep copied metrics and distributions')
    expect(message).toContain('media')
    expect(message).toContain('compare')
  })

  it('names the producing flow, cell, and lane', () => {
    const selected = experiment({
      lumlflow: {
        flow: 'churn',
        slug: 'evaluate',
        lane: 'main',
      },
    })

    const options = deleteExperimentConfirmOptions(vi.fn(), [selected])

    expect(options.message).toContain('churn / evaluate on lane main')
  })

  it('keeps the generic confirmation for experiments without complete lumlflow metadata', () => {
    const selected = experiment({ lumlflow: { flow: 'churn', slug: 'evaluate' } })

    const options = deleteExperimentConfirmOptions(vi.fn(), [selected])

    expect(options.message).toBe('This action is permanent and cannot be undone.')
  })
})
