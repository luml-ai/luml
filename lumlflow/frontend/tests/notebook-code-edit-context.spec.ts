import { afterEach, beforeEach, describe, expect, it, vi } from 'vitest'
import { mount, type VueWrapper } from '@vue/test-utils'
import { createPinia, setActivePinia } from 'pinia'

import type { BranchRecord } from '@/api/slices/workspace/workspace.interface'
import type { ConfirmationOptions } from 'primevue/confirmationoptions'

const toastAdd = vi.fn()

vi.mock('@/api/slices/workspace/workspace.api', async (importOriginal) => ({
  ...(await importOriginal<typeof import('@/api/slices/workspace/workspace.api')>()),
  workspaceApi: {
    cellSource: vi.fn(),
    editCell: vi.fn(),
    editCells: vi.fn(),
    runCell: vi.fn(async () => ({ failed: null })),
    runLane: vi.fn(async () => ({ targets: [] })),
    renameCell: vi.fn(async (slug, to) => ({ renamed_from: slug, slug: to })),
    newCell: vi.fn(async () => ({ slug: 'train_copy' })),
    tree: vi.fn(),
    forkBranch: vi.fn(),
    switchBranch: vi.fn(),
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
import { defineComponent } from 'vue'
import { createRouter, createMemoryHistory, RouterView } from 'vue-router'
import { useUnsavedChangesGuard } from '@/composables/useDiscardConfirm'
import NotebooksLanesListItem from '@/components/notebooks/lanes/NotebooksLanesListItem.vue'
import NotebookToolbar from '@/components/notebooks/NotebookToolbar.vue'
import NotebookCellNode from '@/components/notebooks/cell/NotebookCellNode.vue'
import NotebookCode from '@/components/notebooks/cell/NotebookCode.vue'
import CreateLaneDialog from '@/components/notebooks/lanes/CreateLaneDialog.vue'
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

let lanes: BranchRecord[]
let heads: Record<string, string>
let store: ReturnType<typeof useFlowStore>
let wrapper: VueWrapper

function onScreen(branch: string): void {
  lanes = lanes.map((record) => ({ ...record, checked_out: record.branch === branch }))
  store.branches = lanes
}

function rewind(branch: string): void {
  lanes = lanes.map((record) =>
    record.branch === branch ? { ...record, head_step: record.newest_step - 2 } : record,
  )
}

function conflict(): WorkspaceRefusedError {
  return new WorkspaceRefusedError('`train` has a newer version', 'EditConflict')
}

function shownSource(): string {
  return wrapper.getComponent(UiCodeEditor).props('modelValue')
}

function isEditing(): boolean {
  return wrapper.findAllComponents(UiCodeEditor).some((found) => !found.props('readonly'))
}

function buttonNamed(label: string) {
  return wrapper.findAll('button').find((button) => button.text() === label)
}

async function click(label: string): Promise<void> {
  const button =
    label === 'Run'
      ? wrapper.find('button[title="Save and run"],button[title="Run cell"]')
      : buttonNamed(label)
  if (!button) throw new Error(`no ${label} button`)
  await button.trigger('click')
  await settle()
}

async function edit(draft: string): Promise<void> {
  const editor = wrapper.getComponent(UiCodeEditor)
  expect(editor.props('readonly')).toBe(false)
  editor.vm.$emit('update:modelValue', draft)
  await settle()
}

function forkPromptOpen(): boolean {
  return document.body.querySelector('[role="dialog"]') !== null
}

async function answerForkPrompt(name: string): Promise<void> {
  const input = document.body.querySelector<HTMLInputElement>('[role="dialog"] input')
  if (!input) throw new Error('no fork prompt')
  input.value = name
  input.dispatchEvent(new Event('input'))
  await settle()
  document.body.querySelector<HTMLFormElement>('[role="dialog"] form')?.requestSubmit()
  await settle()
  await settle()
}

beforeEach(async () => {
  for (const fn of Object.values(mocked)) fn.mockClear()
  toastAdd.mockClear()
  confirmRequire.mockClear()
  setActivePinia(createPinia())
  store = useFlowStore()
  lanes = [lane('main', true), lane('sweep', false)]
  heads = { main: 'h-main-1', sweep: 'h-sweep-1' }
  store.branches = lanes

  mocked.cellSource.mockImplementation(async (slug: string, _flow?: string, branch?: string) => ({
    slug,
    branch,
    definition_hash: heads[branch ?? 'main'],
    source: `source of ${slug} on ${branch} at ${heads[branch ?? 'main']}`,
  }))
  mocked.editCell.mockImplementation(async (slug: string, _source, _flow, branch: string) => {
    heads[branch] = `${heads[branch]}+`
    return { slug, branch, definition_hash: heads[branch], written_to_files: true, flags: [] }
  })
  mocked.tree.mockImplementation(async () => ({ branches: lanes, agent_sessions: [] }))
  mocked.forkBranch.mockImplementation(async (name: string, from: string) => {
    lanes = [...lanes, lane(name, false)]
    heads[name] = heads[from]
    return { branch: name, from_branch: from }
  })
  mocked.switchBranch.mockImplementation(async (branch: string) => {
    lanes = lanes.map((record) => ({ ...record, checked_out: record.branch === branch }))
    return {}
  })

  wrapper = mount(
    defineComponent({
      components: { NotebookCode, NotebookToolbar, CreateLaneDialog },
      setup: () => ({ store }),
      template: `
      <NotebookCode slug="train" />
      <NotebookToolbar notebook />
      <CreateLaneDialog :visible="store.isLaneForkPromptVisible" fork-required
        :from="store.forkFrom" @created="store.onLaneCreated"
        @update:visible="store.setLaneForkPromptVisible" />
    `,
    }),
    {
      global: { stubs: { NotebookCellCreator: true } },
      attachTo: document.body,
    },
  )
  await settle()
})

afterEach(() => {
  wrapper.unmount()
  document.body.innerHTML = ''
})

describe('the edit context a save carries', () => {
  it('sends the hash the source was read at as the base, on the lane it was read on', async () => {
    await edit('new source')
    await click('Run')

    expect(mocked.editCell).toHaveBeenCalledWith('train', 'new source', undefined, 'main', {
      base: 'h-main-1',
      force: undefined,
    })
  })

  it('bases a second save on the version the first one wrote', async () => {
    await edit('first')
    await click('Run')
    await edit('second')
    await click('Run')

    expect(mocked.editCell).toHaveBeenCalledTimes(2)
    expect(mocked.editCell.mock.calls[1]?.[4]).toEqual({ base: 'h-main-1+', force: undefined })
    expect(wrapper.find('[data-testid="edit-conflict"]').exists()).toBe(false)
    expect(store.hasUnsavedChanges).toBe(false)
  })

  it('saves on the lane the edit began on and then shows the lane on screen', async () => {
    await edit('new source')
    onScreen('sweep')
    await click('Run')

    expect(mocked.editCell.mock.calls[0]?.[3]).toBe('main')
    expect(shownSource()).toBe('source of train on sweep at h-sweep-1')
  })
})

describe('cancelling an edit', () => {
  it('allows immediate edits and removes the draft on reverting to the saved source', async () => {
    expect(isEditing()).toBe(true)
    for (const label of ['Edit', 'Save', 'Cancel']) expect(buttonNamed(label)).toBeUndefined()
    const original = shownSource()
    await edit('my draft')
    await edit(original)
    expect(buttonNamed('Discard')).toBeUndefined()

    expect(confirmRequire).not.toHaveBeenCalled()
    expect(store.hasUnsavedChanges).toBe(false)
  })

  it('asks before dropping a changed draft and keeps it when the user stays', async () => {
    await edit('my draft')
    await click('Discard')

    expect(confirmRequire).toHaveBeenCalledOnce()
    const options = confirmRequire.mock.calls[0]![0] as ConfirmationOptions
    options.reject?.()
    await settle()

    expect(shownSource()).toBe('my draft')
  })

  it('drops a changed draft once the user confirms', async () => {
    await edit('my draft')
    await click('Discard')
    const options = confirmRequire.mock.calls[0]![0] as ConfirmationOptions
    options.accept?.()
    await settle()

    expect(store.hasUnsavedChanges).toBe(false)
    expect(mocked.editCell).not.toHaveBeenCalled()
  })
})

describe('unsaved changes in the store', () => {
  it('shares edits between open views without losing the saved baseline', async () => {
    const other = mount(NotebookCode, { props: { slug: 'train' } })
    await settle()
    await edit('unsaved')
    const editor = other.getComponent(UiCodeEditor)
    expect(editor.props('modelValue')).toBe('unsaved')
    editor.vm.$emit('update:modelValue', 'updated in expanded cell')
    await settle()
    expect(shownSource()).toBe('updated in expanded cell')
    await click('Discard')
    confirmRequire.mock.calls[0]![0].accept()
    await settle()
    expect(editor.props('modelValue')).toBe('source of train on main at h-main-1')
    expect(store.hasUnsavedChanges).toBe(false)
    other.unmount()
  })

  it('shares a draft across remounts', async () => {
    await edit('my draft')
    wrapper.unmount()
    wrapper = mount(NotebookCode, { props: { slug: 'train' }, attachTo: document.body })
    await settle()

    expect(shownSource()).toBe('my draft')
    expect(store.hasUnsavedChanges).toBe(true)
  })

  it('shares one open confirmation between concurrent callers', async () => {
    let answer!: (discard: boolean) => void
    const ask = vi.fn(() => new Promise<boolean>((resolve) => (answer = resolve)))

    const first = store.shareDiscardConfirmation(ask)
    const second = store.shareDiscardConfirmation(ask)
    answer(true)

    expect(ask).toHaveBeenCalledOnce()
    expect(await first).toBe(true)
    expect(await second).toBe(true)
  })
})

describe('a conflict with a newer version', () => {
  beforeEach(async () => {
    mocked.editCell.mockRejectedValueOnce(conflict())
    await edit('my draft')
    await click('Run')
  })

  it('keeps the draft and offers Overwrite and Keep theirs', () => {
    expect(wrapper.find('[data-testid="edit-conflict"]').exists()).toBe(true)
    expect(buttonNamed('Overwrite')).toBeDefined()
    expect(buttonNamed('Keep theirs')).toBeDefined()
    expect(isEditing()).toBe(true)
  })

  it('sends the same edit with force on Overwrite and shows the saved source', async () => {
    await click('Overwrite')

    expect(mocked.editCell).toHaveBeenCalledTimes(2)
    expect(mocked.editCell.mock.calls[1]).toEqual([
      'train',
      'my draft',
      undefined,
      'main',
      { base: 'h-main-1', force: true },
    ])
    expect(store.hasUnsavedChanges).toBe(false)
    expect(mocked.runCell).toHaveBeenCalledOnce()
    expect(shownSource()).toBe('my draft')
  })

  it('drops the draft on Keep theirs and reloads for the lane on screen', async () => {
    heads.main = 'h-main-agent'
    onScreen('sweep')
    await click('Keep theirs')

    expect(mocked.editCell).toHaveBeenCalledTimes(1)
    expect(mocked.runCell).not.toHaveBeenCalled()
    expect(store.hasUnsavedChanges).toBe(false)
    expect(wrapper.find('[data-testid="edit-conflict"]').exists()).toBe(false)
    expect(mocked.cellSource).toHaveBeenLastCalledWith('train', undefined, 'sweep')
    expect(shownSource()).toBe('source of train on sweep at h-sweep-1')
  })
})

describe('a refusal that is not a conflict', () => {
  it('shows a plain error, keeps the draft, and offers no conflict choices', async () => {
    mocked.editCell.mockRejectedValueOnce(
      new WorkspaceRefusedError('`train` cannot be edited with empty source', 'FlowError'),
    )
    await edit('my draft')
    await click('Run')

    expect(toastAdd).toHaveBeenCalledWith(
      expect.objectContaining({
        severity: 'error',
        detail: '`train` cannot be edited with empty source',
      }),
    )
    expect(isEditing()).toBe(true)
    expect(buttonNamed('Overwrite')).toBeUndefined()
    expect(mocked.runCell).not.toHaveBeenCalled()
    expect(shownSource()).toBe('my draft')
    expect(buttonNamed('Keep theirs')).toBeUndefined()
  })
})

describe('a save after the edit lane was rewound', () => {
  it('forks the lane first, then saves the draft there with the base it began from', async () => {
    await edit('my draft')
    rewind('main')
    await click('Run')

    expect(forkPromptOpen()).toBe(true)
    expect(mocked.editCell).not.toHaveBeenCalled()

    await answerForkPrompt('sweep2')

    expect(mocked.forkBranch).toHaveBeenCalledWith('sweep2', 'main', undefined)
    expect(mocked.switchBranch).toHaveBeenCalledWith('sweep2', expect.any(String), undefined)
    expect(store.currentBranch?.branch).toBe('sweep2')
    expect(mocked.runCell).toHaveBeenCalledWith('train', undefined, 'sweep2')
    expect(mocked.editCell).toHaveBeenCalledWith('train', 'my draft', undefined, 'sweep2', {
      base: 'h-main-1',
      force: undefined,
    })
  })

  it('keeps the screen where it is when the edit lane is not on screen', async () => {
    await edit('my draft')
    onScreen('sweep')
    rewind('main')
    await click('Run')
    await answerForkPrompt('tune')

    expect(mocked.forkBranch).toHaveBeenCalledWith('tune', 'main', undefined)
    expect(mocked.switchBranch).not.toHaveBeenCalled()
    expect(store.currentBranch?.branch).toBe('sweep')
    expect(mocked.editCell.mock.calls[0]?.[3]).toBe('tune')
  })

  it('keeps the draft on the original lane when the prompt is dismissed', async () => {
    await edit('my draft')
    rewind('main')
    await click('Run')
    wrapper.findComponent(CreateLaneDialog).vm.$emit('update:visible', false)
    await settle()

    expect(mocked.editCell).not.toHaveBeenCalled()
    expect(mocked.forkBranch).not.toHaveBeenCalled()
    expect(isEditing()).toBe(true)
    expect(shownSource()).toBe('my draft')
    expect(mocked.runCell).not.toHaveBeenCalled()
  })
})

describe('running code', () => {
  it('runs unchanged code without saving and locks the editor until the run ends', async () => {
    let finish!: () => void
    mocked.runCell.mockImplementationOnce(
      () =>
        new Promise((resolve) => {
          finish = () => resolve({ failed: null })
        }),
    )
    await click('Run')
    expect(mocked.editCell).not.toHaveBeenCalled()
    expect(mocked.runCell).toHaveBeenCalledOnce()
    expect(isEditing()).toBe(false)
    expect(wrapper.get('[aria-label="Running train"]').attributes('disabled')).toBeDefined()
    finish()
    await settle()
    expect(isEditing()).toBe(true)
  })

  it('retains the draft until acknowledgement and rebases new typing on that save', async () => {
    let finish!: () => void
    mocked.editCell.mockImplementationOnce(
      () =>
        new Promise((resolve) => {
          finish = () => resolve({ definition_hash: 'confirmed' })
        }),
    )
    await edit('first')
    await click('Run')
    expect(wrapper.text()).toContain('Unsaved changes')
    expect(mocked.runCell).not.toHaveBeenCalled()
    await edit('first\nsecond')
    finish()
    await settle()
    expect(mocked.editCell.mock.calls[0]?.[1]).toBe('first')
    expect(mocked.runCell).toHaveBeenCalledOnce()
    expect(shownSource()).toBe('first\nsecond')
    expect(wrapper.getComponent(UiCodeEditor).props('changedLines')).toEqual([2])
    await click('Run')
    expect(mocked.editCell.mock.calls[1]?.[4]).toMatchObject({ base: 'confirmed' })
    expect(store.hasUnsavedChanges).toBe(false)
  })

  it('marks deletion boundaries and individual replacements without marking shifted lines', async () => {
    mocked.cellSource.mockResolvedValueOnce({
      branch: 'main',
      source: 'a\nb\nc\nd\ne\nf',
      definition_hash: 'base',
    })
    wrapper.unmount()
    wrapper = mount(NotebookCode, { props: { slug: 'train' } })
    await settle()
    await edit('a\nc\nd\nnew\nf')
    expect(wrapper.getComponent(UiCodeEditor).props('changedLines')).toEqual([2, 4])
    await edit('a\nb\nc\nd\ne')
    expect(wrapper.getComponent(UiCodeEditor).props('changedLines')).toEqual([5])
  })

  it('does not resume a pending run after the draft was discarded on navigation', async () => {
    let finish!: () => void
    mocked.editCell.mockImplementationOnce(
      () =>
        new Promise((resolve) => {
          finish = () => resolve({ definition_hash: 'saved' })
        }),
    )
    await edit('new version')
    await click('Run')
    store.discardDrafts()
    finish()
    await settle()
    expect(mocked.runCell).not.toHaveBeenCalled()
    expect(store.hasUnsavedChanges).toBe(false)
  })

  it('locks for a live run or agent and keeps the text', async () => {
    await edit('work in progress')
    store.liveRuns = [{ run_id: 'r', slug: 'train', phase: 'running' }]
    await settle()
    expect(isEditing()).toBe(false)
    store.liveRuns = []
    const now = Date.now()
    store.agentClaims = [
      {
        branch_id: 'b-main',
        branch: 'main',
        slug: 'train',
        actor: 'a',
        label: 'Agent',
        since: now,
        last: now,
      },
    ]
    await settle()
    expect(isEditing()).toBe(false)
    store.agentClaims = []
    await settle()
    expect(isEditing()).toBe(true)
    expect(shownSource()).toBe('work in progress')
  })

  it('saves and runs the selected draft from the toolbar', async () => {
    store.selectCell('train')
    await edit('revised')
    const run = wrapper.getComponent(NotebookToolbar).get('[aria-label="Run cell"]')
    expect(run.attributes('title')).toBe('Save and run')
    await run.trigger('click')
    await settle()
    expect(mocked.editCell.mock.calls[0]?.slice(0, 2)).toEqual(['train', 'revised'])
    expect(mocked.runCell).toHaveBeenCalledWith('train', undefined, 'main')
    expect(store.hasUnsavedChanges).toBe(false)
  })

  it('copies a draft from the toolbar but duplicates the saved source', async () => {
    const writeText = vi.fn()
    vi.stubGlobal('navigator', { ...navigator, clipboard: { writeText } })
    try {
      const original = shownSource()
      store.selectCell('train')
      await edit('in progress')
      const toolbar = wrapper.getComponent(NotebookToolbar)
      await toolbar.get('[aria-label="Copy code"]').trigger('click')
      expect(writeText).toHaveBeenCalledWith('in progress')
      await toolbar.get('[aria-label="Duplicate cell"]').trigger('click')
      await settle()
      expect(mocked.newCell).toHaveBeenCalledWith(
        expect.objectContaining({ source: original, after: 'train' }),
      )
      expect(store.selectedCellId).toBe('train_copy')
      expect(store.drafts.get('train')?.source).toBe('in progress')
      expect(store.drafts.has('train_copy')).toBe(false)
    } finally {
      vi.unstubAllGlobals()
    }
  })

  it('keeps toolbar actions on the renamed cell until it leaves the lane', async () => {
    store.selectCell('train')
    mocked.cellsList.mockResolvedValueOnce({ cells: [{ slug: 'fit', kinds: {}, consumes: {} }] })
    await store.renameCell('train', 'fit')
    expect(store.selectedCellId).toBe('fit')
    mocked.cellsList.mockResolvedValueOnce({ cells: [] })
    await store.fetchCells()
    expect(store.selectedCellId).toBeNull()
  })

  it('copies the draft, duplicates the saved source and follows a rename', async () => {
    const writeText = vi.fn()
    vi.stubGlobal('navigator', { ...navigator, clipboard: { writeText } })
    try {
      const original = shownSource()
      await edit('unsaved')
      await wrapper.get('[aria-label="Copy code"]').trigger('click')
      expect(writeText).toHaveBeenCalledWith('unsaved')
      await store.duplicateCell('train')
      expect(mocked.newCell).toHaveBeenCalledWith(expect.objectContaining({ source: original }))
      expect(shownSource()).toBe('unsaved')
      await store.renameCell('train', 'fit')
      await store.runCell('fit')
      expect(mocked.editCell).toHaveBeenCalledWith(
        'fit',
        'unsaved',
        undefined,
        'main',
        expect.anything(),
      )
    } finally {
      vi.unstubAllGlobals()
    }
  })

  it('shows the same changed lines in canvas Code and saves from the output tab', async () => {
    await edit('inserted\n' + shownSource())
    expect(wrapper.getComponent(UiCodeEditor).props('changedLines')).toEqual([1])
    wrapper.unmount()
    wrapper = mount(NotebookCellNode, {
      props: {
        asset: {
          id: 'train',
          name: 'train',
          type: 'model',
          produces: ['model'],
          unmaterialized: true,
          failed: false,
        },
        cell: {
          slug: 'train',
          state: 'unmaterialized',
          primary: 'model',
          kinds: { model: 'model' },
          consumes: {},
          causes: [],
          reused: false,
          cost_seconds: null,
          order: '1',
          changed_step: 1,
          mat_id: null,
        },
      },
      global: { stubs: { NotebookCellHeader: true, CellOutputTabContent: true } },
    })
    await settle()
    expect(wrapper.text()).toContain('Unsaved changes')
    await click('Code')
    expect(shownSource()).toMatch(/^inserted\n/)
    expect(wrapper.getComponent(UiCodeEditor).props('changedLines')).toEqual([1])
    await click('Model')
    expect(wrapper.findComponent(UiCodeEditor).exists()).toBe(false)
    await click('Run')
    expect(mocked.editCell.mock.calls[0]?.[1]).toMatch(/^inserted\n/)
    expect(mocked.runCell).toHaveBeenCalledOnce()
    expect(wrapper.text()).not.toContain('Unsaved changes')
  })
})

async function choose(label: string) {
  const button = [...document.querySelectorAll<HTMLButtonElement>('[role="dialog"] button')].find(
    (node) => node.textContent?.trim() === label,
  )
  expect(button).toBeDefined()
  button!.click()
  await settle()
}

describe('rerunning a lane with drafts', () => {
  beforeEach(async () => {
    await edit('first')
    const second = mount(NotebookCode, { props: { slug: 'score' } })
    await settle()
    second.getComponent(UiCodeEditor).vm.$emit('update:modelValue', 'second')
    await settle()
    second.unmount()
    await click('Run all')
    expect(document.body.textContent).toContain('2 cells have unsaved changes')
  })

  it('stops at a conflict without rolling back earlier saves', async () => {
    mocked.editCells.mockResolvedValueOnce({
      saved: [{ definition_hash: 'saved' }],
      error: { kind: 'EditConflict', message: 'Score has a newer version' },
    })
    await choose('Save and run all')
    expect(mocked.runLane).not.toHaveBeenCalled()
    expect(store.drafts.has('train')).toBe(false)
    expect(store.drafts.get('score')?.source).toBe('second')
    expect(store.drafts.get('score')?.conflicted).toBe(true)
  })

  it('keeps unsaved drafts and skips the lane run on a save failure', async () => {
    mocked.editCells.mockResolvedValueOnce({ saved: [], error: { message: 'Cannot save' } })
    await choose('Save and run all')
    expect(mocked.runLane).not.toHaveBeenCalled()
    expect(store.drafts.size).toBe(2)
    expect(toastAdd).toHaveBeenCalledWith(expect.objectContaining({ detail: 'Cannot save' }))
  })

  it('cancels the lane run if the fork dialog is dismissed', async () => {
    rewind('main')
    await choose('Run saved code')
    expect(forkPromptOpen()).toBe(true)
    wrapper.getComponent(CreateLaneDialog).vm.$emit('update:visible', false)
    await settle()
    expect(mocked.runLane).not.toHaveBeenCalled()
    expect(store.drafts.size).toBe(2)
  })

  it('runs saved code and leaves both drafts in place', async () => {
    await choose('Run saved code')
    expect(mocked.editCells).not.toHaveBeenCalled()
    expect(mocked.editCell).not.toHaveBeenCalled()
    expect(mocked.runLane).toHaveBeenCalledOnce()
    expect(store.drafts.size).toBe(2)
  })

  it('cancels without saving or running', async () => {
    await choose('Cancel')
    expect(mocked.editCells).not.toHaveBeenCalled()
    expect(mocked.editCell).not.toHaveBeenCalled()
    expect(mocked.runLane).not.toHaveBeenCalled()
    expect(store.drafts.size).toBe(2)
  })

  it('asks for a fork after the choice and saves and runs on the new lane', async () => {
    rewind('main')
    mocked.editCells.mockResolvedValueOnce({
      saved: [{ definition_hash: 'train-saved' }, { definition_hash: 'score-saved' }],
    })
    await choose('Save and run all')
    expect(mocked.editCells).not.toHaveBeenCalled()
    await answerForkPrompt('tune')
    expect(mocked.editCells).toHaveBeenCalledWith(
      [
        { slug: 'train', source: 'first', base: 'h-main-1' },
        { slug: 'score', source: 'second', base: 'h-main-1' },
      ],
      undefined,
      'tune',
    )
    expect(mocked.runLane).toHaveBeenCalledWith(undefined, 'tune')
    expect(store.hasUnsavedChanges).toBe(false)
  })
})

describe('leaving a draft', () => {
  it('lets the user keep editing or discard before switching lanes', async () => {
    await edit('my draft')
    const laneItem = mount(NotebooksLanesListItem, {
      props: {
        lane: {
          id: 'sweep',
          name: 'sweep',
          stepsLabel: null,
          updatedAgo: '',
          parentId: null,
          state: 'active',
          children: [],
        },
      },
      global: { directives: { 'overflow-tooltip': () => {} } },
    })
    await laneItem.get('button').trigger('click')
    const first = confirmRequire.mock.calls[0]![0] as ConfirmationOptions
    expect(first.header).toBe('Discard unsaved changes?')
    first.reject?.()
    await settle()
    expect(mocked.switchBranch).not.toHaveBeenCalled()
    expect(shownSource()).toBe('my draft')
    await laneItem.get('button').trigger('click')
    confirmRequire.mock.calls[1]![0].accept()
    await settle()
    expect(store.currentBranch?.branch).toBe('sweep')
    expect(store.hasUnsavedChanges).toBe(false)
    expect(shownSource()).toContain('on sweep')
    laneItem.unmount()
  })

  it('guards the flow, page and browser while allowing view changes', async () => {
    const router = createRouter({
      history: createMemoryHistory(),
      routes: [
        {
          path: '/flow',
          component: defineComponent({ setup: useUnsavedChangesGuard, template: '<div />' }),
        },
        { path: '/other', component: { template: '<div />' } },
      ],
    })
    await router.push('/flow?directory=one&view=notebook')
    const page = mount(RouterView, { global: { plugins: [router] } })
    await edit('my draft')
    expect(window.dispatchEvent(new Event('beforeunload', { cancelable: true }))).toBe(false)
    await router.push('/flow?directory=one&view=canvas')
    expect(confirmRequire).not.toHaveBeenCalled()
    expect(store.hasUnsavedChanges).toBe(true)
    const changing = router.push('/flow?directory=two')
    await settle()
    confirmRequire.mock.calls[0]![0].reject()
    await changing
    expect(router.currentRoute.value.query.directory).toBe('one')
    expect(store.hasUnsavedChanges).toBe(true)
    const leaving = router.push('/other')
    await settle()
    confirmRequire.mock.calls[1]![0].accept()
    await leaving
    expect(store.hasUnsavedChanges).toBe(false)
    expect(window.dispatchEvent(new Event('beforeunload', { cancelable: true }))).toBe(true)
    page.unmount()
  })
})
