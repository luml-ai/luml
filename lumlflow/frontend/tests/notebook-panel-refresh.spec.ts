import { afterEach, beforeEach, describe, expect, it, vi } from 'vitest'
import { mount, type VueWrapper } from '@vue/test-utils'
import { createPinia, setActivePinia } from 'pinia'

import type { BranchRecord, CellSummary } from '@/api/slices/workspace/workspace.interface'

const toastAdd = vi.fn()

vi.mock('@/api/slices/workspace/workspace.api', async (importOriginal) => ({
  ...(await importOriginal<typeof import('@/api/slices/workspace/workspace.api')>()),
  workspaceApi: {
    assetPreview: vi.fn(),
    cellLogs: vi.fn(),
    cellSource: vi.fn(),
    editCell: vi.fn(),
    tree: vi.fn(),
    cellsList: vi.fn(async () => ({ cells: [] })),
    journalSince: vi.fn(async () => ({ transactions: [] })),
  },
}))
const confirmRequire = vi.hoisted(() => vi.fn())
vi.mock('primevue', async (importOriginal) => ({
  ...(await importOriginal<typeof import('primevue')>()),
  useToast: () => ({ add: toastAdd }),
  useConfirm: () => ({ require: confirmRequire }),
}))
vi.mock('primevue/usetoast', () => ({ useToast: () => ({ add: toastAdd }) }))

import { workspaceApi, WorkspaceRefusedError } from '@/api/slices/workspace/workspace.api'
import ExpandedCell from '@/components/notebooks/cell/ExpandedCell.vue'
import NotebookCode from '@/components/notebooks/cell/NotebookCode.vue'
import NotebookLogs from '@/components/notebooks/cell/NotebookLogs.vue'
import NotebookOutput from '@/components/notebooks/cell/NotebookOutput.vue'
import CellOutputTabContent from '@/components/notebooks/cell/preview/CellOutputTabContent.vue'
import UiCodeEditor from '@/components/ui/code-editor/UiCodeEditor.vue'
import { useFlowStore } from '@/store/flow'
import { settle } from './fakes'

const mocked = workspaceApi as unknown as Record<string, ReturnType<typeof vi.fn>>

function lane(branch: string, checkedOut: boolean): BranchRecord {
  return {
    branch,
    branch_id: `b-${branch}`,
    checked_out: checkedOut,
    head_step: 5,
    newest_step: 5,
    parent: null,
    parent_step: null,
  } as unknown as BranchRecord
}

function summary(overrides: Partial<CellSummary>): CellSummary {
  return {
    slug: 'train',
    state: 'synced',
    primary: 'model',
    kinds: { model: 'model' },
    consumes: {},
    cost_seconds: 1,
    causes: [],
    reused: false,
    changed_step: 1,
    order: '1',
    mat_id: 'm-1',
    ...overrides,
  }
}

let results: Record<string, string>
let versions: Record<string, string>
let store: ReturnType<typeof useFlowStore>
let wrapper: VueWrapper

function onScreen(branch: string): void {
  store.branches = store.branches.map((record) => ({
    ...record,
    checked_out: record.branch === branch,
  }))
}

function cellListReports(overrides: Partial<CellSummary>): void {
  const current = store.cells.find((cell) => cell.slug === 'train')
  store.cells = [summary({ ...current, ...overrides })]
}

function shownPreview(): unknown {
  return wrapper.findComponent(CellOutputTabContent).props('content')
}

function shownSource() {
  return wrapper.getComponent(UiCodeEditor).props('modelValue')
}

function preview(result: string) {
  return {
    preview: { blocks: [{ kind: 'text', text: result }], truncated: false },
  }
}

beforeEach(() => {
  for (const fn of Object.values(mocked)) fn.mockClear()
  toastAdd.mockClear()
  setActivePinia(createPinia())
  store = useFlowStore()
  store.branches = [lane('main', true), lane('sweep', false)]
  store.cells = [summary({})]
  results = { main: 'result m-1', sweep: 'result on sweep' }
  versions = { main: 'h-main-1', sweep: 'h-sweep-1' }

  mocked.assetPreview.mockImplementation(async (_target, _flow, branch: string) =>
    preview(results[branch] ?? ''),
  )
  mocked.cellLogs.mockImplementation(async (slug: string, _flow, branch: string) => ({
    slug,
    branch,
    logs: `logs of ${results[branch]}`,
  }))
  mocked.cellSource.mockImplementation(async (slug: string, _flow, branch: string) => ({
    slug,
    branch,
    definition_hash: versions[branch],
    source: `source of ${slug} on ${branch} at ${versions[branch]}`,
  }))
  mocked.editCell.mockImplementation(async (slug: string, _source, _flow, branch: string, edit) => {
    if (edit.base !== versions[branch] && !edit.force) {
      throw new WorkspaceRefusedError(`\`${slug}\` has a newer version`, 'EditConflict')
    }
    return { slug, branch, definition_hash: `${versions[branch]}+`, flags: [] }
  })
  mocked.tree.mockImplementation(async () => ({ branches: store.branches, agent_sessions: [] }))
})

afterEach(() => {
  wrapper.unmount()
  document.body.innerHTML = ''
})

describe('the expanded cell', () => {
  async function expand(overrides: Partial<CellSummary>) {
    cellListReports(overrides)
    wrapper = mount(ExpandedCell, {
      props: { cell: store.cells[0]!, visible: true },
      global: { stubs: { teleport: true } },
    })
    await settle()
  }

  it('opens the first output and shows one panel at a time, including failed previews', async () => {
    mocked.assetPreview.mockResolvedValueOnce({
      preview: { blocks: [{ block: 'markdown', text: 'Model details' }], truncated: false },
    })
    await expand({ kinds: { model: 'model', scores: 'metric' } })
    const tabs = wrapper.findAll('[role="tab"]')
    expect(tabs.map((tab) => tab.text())).toEqual(['Model', 'Scores', 'Code', 'Logs'])
    expect(wrapper.text()).toContain('Model details')
    expect(mocked.assetPreview).toHaveBeenCalledOnce()
    expect(mocked.cellSource).not.toHaveBeenCalled()
    expect(mocked.cellLogs).not.toHaveBeenCalled()

    mocked.assetPreview.mockRejectedValueOnce(new Error('Scores unavailable'))
    await tabs[1]!.trigger('click')
    await settle()
    expect(mocked.assetPreview).toHaveBeenLastCalledWith('train.scores', undefined, 'main')
    expect(wrapper.text()).toContain('Scores unavailable')
    expect(wrapper.text()).not.toContain('Model details')

    await tabs[3]!.trigger('click')
    await settle()
    expect(wrapper.text()).toContain('logs of result m-1')
    expect(wrapper.text()).not.toContain('Scores unavailable')
  })

  it('opens Code without outputs and keeps the shared draft when switching tabs', async () => {
    await expand({ kinds: {}, primary: null })
    expect(shownSource()).toContain('source of train')
    wrapper.getComponent(UiCodeEditor).vm.$emit('update:modelValue', 'draft')
    await settle()
    const tabs = wrapper.findAll('[role="tab"]')
    await tabs[1]!.trigger('click')
    expect(wrapper.findComponent(UiCodeEditor).exists()).toBe(false)
    await tabs[0]!.trigger('click')
    await settle()
    expect(shownSource()).toBe('draft')
    expect(wrapper.find('[aria-label="Save and run train"]').exists()).toBe(true)
    expect(wrapper.text()).toContain('Discard')
  })

  it('opens the rendered note before Code and Logs for a note cell', async () => {
    mocked.cellSource.mockResolvedValueOnce({ doc: 'Training notes' })
    await expand({ note: true, kinds: {}, primary: null })
    expect(wrapper.findAll('[role="tab"]').map((tab) => tab.text())).toEqual([
      'Note',
      'Code',
      'Logs',
    ])
    expect(wrapper.text()).toContain('Training notes')
  })
})

describe('the output panel', () => {
  beforeEach(async () => {
    wrapper = mount(NotebookOutput, { props: { slug: 'train', name: 'model' } })
    await settle()
  })

  it('reloads and shows the new result after a rerun', async () => {
    results.main = 'result m-2'
    cellListReports({ mat_id: 'm-2' })
    await settle()

    expect(mocked.assetPreview).toHaveBeenCalledTimes(2)
    expect(shownPreview()).toEqual({
      status: 'ready',
      blocks: [{ kind: 'text', text: 'result m-2' }],
      truncated: false,
    })
  })

  it('makes no new request when a refresh changes neither version nor result', async () => {
    cellListReports({ state: 'synced', causes: [] })
    await settle()

    expect(mocked.assetPreview).toHaveBeenCalledTimes(1)
  })

  it('keeps the latest reload when an earlier one answers last', async () => {
    let answerEarlier: () => void = () => {}
    mocked.assetPreview.mockImplementationOnce(
      () => new Promise((resolve) => (answerEarlier = () => resolve(preview('result m-2')))),
    )
    cellListReports({ mat_id: 'm-2' })
    await settle()
    results.main = 'result m-3'
    cellListReports({ mat_id: 'm-3' })
    await settle()
    answerEarlier()
    await settle()

    expect(shownPreview()).toEqual({
      status: 'ready',
      blocks: [{ kind: 'text', text: 'result m-3' }],
      truncated: false,
    })
  })

  it('drops the failure of a superseded reload', async () => {
    let failEarlier: () => void = () => {}
    mocked.assetPreview.mockImplementationOnce(
      () => new Promise((_resolve, reject) => (failEarlier = () => reject(new Error('gone')))),
    )
    cellListReports({ mat_id: 'm-2' })
    await settle()
    results.main = 'result m-3'
    cellListReports({ mat_id: 'm-3' })
    await settle()
    failEarlier()
    await settle()

    expect(shownPreview()).toMatchObject({ status: 'ready' })
  })
})

describe('the logs panel', () => {
  beforeEach(async () => {
    results.main = 'result m-2'
    store.cells = [summary({ mat_id: 'm-2' })]
    wrapper = mount(NotebookLogs, { props: { slug: 'train' } })
    await settle()
  })

  it('shows the logs of the restored result after a rewind', async () => {
    expect(wrapper.text()).toContain('logs of result m-2')

    results.main = 'result m-1'
    cellListReports({ mat_id: 'm-1' })
    await settle()

    expect(wrapper.text()).toContain('logs of result m-1')
    expect(wrapper.text()).not.toContain('m-2')
  })

  it('follows a lane switch', async () => {
    onScreen('sweep')
    await settle()

    expect(mocked.cellLogs).toHaveBeenLastCalledWith('train', undefined, 'sweep')
    expect(wrapper.text()).toContain('logs of result on sweep')
  })

  it('does not reload when only the version changes', async () => {
    cellListReports({ changed_step: 7 })
    await settle()

    expect(mocked.cellLogs).toHaveBeenCalledTimes(1)
  })
})

describe('the code panel', () => {
  beforeEach(async () => {
    wrapper = mount(NotebookCode, { props: { slug: 'train' }, attachTo: document.body })
    await settle()
  })

  it("shows the other lane's source after a lane switch", async () => {
    expect(shownSource()).toBe('source of train on main at h-main-1')

    onScreen('sweep')
    cellListReports({ changed_step: 3, mat_id: 'm-sweep' })
    await settle()

    expect(shownSource()).toBe('source of train on sweep at h-sweep-1')
  })

  it('reloads on a new version and not on a new result', async () => {
    cellListReports({ mat_id: 'm-2' })
    await settle()
    expect(mocked.cellSource).toHaveBeenCalledTimes(1)

    versions.main = 'h-main-2'
    cellListReports({ changed_step: 2 })
    await settle()

    expect(mocked.cellSource).toHaveBeenCalledTimes(2)
    expect(shownSource()).toBe('source of train on main at h-main-2')
  })

  it('keeps a draft and its edit context when a newer version arrives', async () => {
    wrapper
      .findAllComponents(UiCodeEditor)
      .find((found) => !found.props('readonly'))
      ?.vm.$emit('update:modelValue', 'my draft')
    await settle()

    versions.main = 'h-main-agent'
    cellListReports({ changed_step: 2 })
    await settle()

    expect(mocked.cellSource).toHaveBeenCalledTimes(2)
    expect(shownSource()).toBe('my draft')

    await wrapper.get('button[title="Save and run"]').trigger('click')
    await settle()

    expect(mocked.editCell).toHaveBeenCalledWith('train', 'my draft', undefined, 'main', {
      base: 'h-main-1',
      force: undefined,
    })
    expect(wrapper.find('[data-testid="edit-conflict"]').exists()).toBe(true)
    expect(shownSource()).toBe('my draft')
  })

  it('shows the newly selected cell when cells share a version', async () => {
    store.cells = [summary({}), summary({ slug: 'score', order: '2' })]
    await wrapper.setProps({ slug: 'score' })
    await settle()

    expect(mocked.cellSource).toHaveBeenLastCalledWith('score', undefined, 'main')
    expect(shownSource()).toBe('source of score on main at h-main-1')
    expect(wrapper.text()).not.toContain('Unsaved changes')
  })
})
