import { beforeEach, describe, expect, it, vi } from 'vitest'
import { flushPromises, mount } from '@vue/test-utils'
import { createPinia, setActivePinia } from 'pinia'

const added = vi.fn()

vi.mock('primevue', async (importOriginal) => ({
  ...(await importOriginal<typeof import('primevue')>()),
  useToast: () => ({ add: added }),
}))
vi.mock('primevue/usetoast', () => ({ useToast: () => ({ add: added }) }))

import { WorkspaceRefusedError, workspaceApi } from '@/api/slices/workspace/workspace.api'
import type {
  BranchTree,
  CellsPage,
  JournalPage,
  RepairedFlow,
  SavedSettings,
} from '@/api/slices/workspace/workspace.interface'
import NotebookOpenFailure from '@/components/notebooks/NotebookOpenFailure.vue'
import { useFlowStore } from '@/store/flow'

const FLOW = '/work/dd.flow'

function refuseEverything(error: Error) {
  vi.spyOn(workspaceApi, 'tree').mockRejectedValue(error)
  vi.spyOn(workspaceApi, 'cellsList').mockRejectedValue(error)
  vi.spyOn(workspaceApi, 'journalSince').mockRejectedValue(error)
  vi.spyOn(workspaceApi, 'getSettings').mockRejectedValue(error)
}

function answerEverything() {
  vi.spyOn(workspaceApi, 'tree').mockResolvedValue({
    branches: [],
    agent_sessions: [],
  } as unknown as BranchTree)
  vi.spyOn(workspaceApi, 'cellsList').mockResolvedValue({ cells: [] } as unknown as CellsPage)
  vi.spyOn(workspaceApi, 'journalSince').mockResolvedValue({
    transactions: [],
  } as unknown as JournalPage)
  vi.spyOn(workspaceApi, 'getSettings').mockResolvedValue({
    settings: { reactivity: 'auto', eager_cost_threshold_s: 5 },
  } as unknown as SavedSettings)
}

beforeEach(() => {
  added.mockClear()
  vi.restoreAllMocks()
  setActivePinia(createPinia())
})

describe('a notebook that cannot be opened', () => {
  it('is reported once, in place, when another Flow holds it', async () => {
    refuseEverything(
      new WorkspaceRefusedError(
        'This notebook is already open in another lumlflow (pid 42).',
        'FlowOpenElsewhere',
      ),
    )
    const store = useFlowStore()

    store.setFlow(FLOW)
    await flushPromises()

    expect(store.openFailure).toEqual({
      kind: 'elsewhere',
      message: 'This notebook is already open in another lumlflow (pid 42).',
      repairable: false,
    })
    expect(added).not.toHaveBeenCalled()
  })

  it('is reported once, in place, when the folder holds no notebook', async () => {
    refuseEverything(new WorkspaceRefusedError('no flow at /work/dd.flow', 'FlowNotFound'))
    const store = useFlowStore()

    store.setFlow(FLOW)
    await flushPromises()

    expect(store.openFailure).toEqual({
      kind: 'missing',
      message: 'no flow at /work/dd.flow',
      repairable: false,
    })
    expect(added).not.toHaveBeenCalled()
  })

  it('offers the repair for a journal that steps backwards, then opens', async () => {
    refuseEverything(
      new WorkspaceRefusedError('line 6 steps backwards', 'JournalCorruption', {
        repairable: true,
      } as never),
    )
    const store = useFlowStore()
    store.setFlow(FLOW)
    await flushPromises()
    expect(store.openFailure?.repairable).toBe(true)

    const message =
      'The journal now ends at step 5: 3 journal entries after it were left out. ' +
      'The original journal is kept at /work/dd.flow/.lumlflow/journal.jsonl.corrupt-1.'
    const repair = vi
      .spyOn(workspaceApi, 'repairFlow')
      .mockResolvedValue({ repaired: true, message } as RepairedFlow)
    answerEverything()
    await store.repairFlow()
    await flushPromises()

    expect(repair).toHaveBeenCalledWith(FLOW)
    expect(store.openFailure).toBeNull()
    expect(added).toHaveBeenCalledTimes(1)
    expect(added).toHaveBeenCalledWith(
      expect.objectContaining({ severity: 'success', detail: message }),
    )
  })

  it('warns when the repair leaves another lane only in the backup', async () => {
    refuseEverything(
      new WorkspaceRefusedError('line 6 steps backwards', 'JournalCorruption', {
        repairable: true,
      } as never),
    )
    const store = useFlowStore()
    store.setFlow(FLOW)
    await flushPromises()

    const message =
      'The journal now ends at step 4: 4 journal entries after it were left out. ' +
      'Lane exp is not checked out, so its changes after step 4 are only in the backup file.'
    vi.spyOn(workspaceApi, 'repairFlow').mockResolvedValue({
      repaired: true,
      message,
      lost_lanes: ['exp'],
      lost_unknown: false,
    } as RepairedFlow)
    answerEverything()
    await store.repairFlow()
    await flushPromises()

    expect(added).toHaveBeenCalledTimes(1)
    expect(added).toHaveBeenCalledWith(
      expect.objectContaining({ severity: 'warn', detail: message }),
    )
  })

  it('does not show a late refusal of the previous notebook on the next one', async () => {
    const OTHER = '/work/other.flow'
    let refuse: (error: Error) => void = () => {}
    const late = new Promise<never>((_, reject) => {
      refuse = reject
    })
    answerEverything()
    for (const method of ['tree', 'cellsList', 'journalSince', 'getSettings'] as const) {
      const answer = (
        workspaceApi[method] as unknown as { getMockImplementation(): unknown }
      ).getMockImplementation() as (...args: unknown[]) => Promise<unknown>
      vi.spyOn(workspaceApi, method).mockImplementation(((flow?: string) =>
        flow === FLOW ? late : answer(flow)) as never)
    }
    const store = useFlowStore()

    store.setFlow(FLOW)
    store.setFlow(OTHER)
    await flushPromises()
    refuse(
      new WorkspaceRefusedError('line 6 steps backwards', 'JournalCorruption', {
        repairable: true,
      } as never),
    )
    await flushPromises()

    expect(store.currentFlow).toBe(OTHER)
    expect(store.openFailure).toBeNull()
    expect(added).not.toHaveBeenCalled()
  })
})

describe('NotebookOpenFailure', () => {
  it('asks for a repair when the journal can be repaired', async () => {
    const wrapper = mount(NotebookOpenFailure, {
      props: { failure: { kind: 'journal', message: 'line 6', repairable: true } },
    })

    expect(wrapper.text()).toContain("This notebook's history is inconsistent")
    await wrapper.get('[data-testid="notebook-open-failure-action"]').trigger('click')
    expect(wrapper.emitted('repair')).toHaveLength(1)
  })

  it('offers no action for a journal it cannot repair', () => {
    const wrapper = mount(NotebookOpenFailure, {
      props: { failure: { kind: 'journal', message: 'line 3', repairable: false } },
    })

    expect(wrapper.text()).toContain("This notebook's history can't be read")
    expect(wrapper.text()).toContain('line 3')
    expect(wrapper.find('[data-testid="notebook-open-failure-action"]').exists()).toBe(false)
  })

  it('asks to try again when the notebook is open elsewhere', async () => {
    const wrapper = mount(NotebookOpenFailure, {
      props: { failure: { kind: 'elsewhere', message: 'pid 42', repairable: false } },
    })

    expect(wrapper.text()).toContain('This notebook is already open in another Flow')
    await wrapper.get('[data-testid="notebook-open-failure-action"]').trigger('click')
    expect(wrapper.emitted('retry')).toHaveLength(1)
  })
})
