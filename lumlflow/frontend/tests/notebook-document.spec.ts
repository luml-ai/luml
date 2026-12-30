import { afterEach, beforeEach, describe, expect, it, vi } from 'vitest'
import { flushPromises, mount, type VueWrapper } from '@vue/test-utils'
import { createPinia, setActivePinia } from 'pinia'
import { Menu } from 'primevue'
import type { CellSummary } from '@/api/slices/workspace/workspace.interface'
import NotebookBaseView from '@/components/notebooks/NotebookBaseView.vue'
import NotebookOutput from '@/components/notebooks/cell/NotebookOutput.vue'
import NotebookToolbar from '@/components/notebooks/NotebookToolbar.vue'
import { useFlowStore } from '@/store/flow'

const confirm = vi.hoisted(() => vi.fn())
vi.mock('primevue', async (original) => ({
  ...(await original<typeof import('primevue')>()),
  useToast: () => ({ add: vi.fn() }),
  useConfirm: () => ({ require: confirm }),
}))
vi.mock('primevue/usetoast', () => ({ useToast: () => ({ add: vi.fn() }) }))

let store: ReturnType<typeof useFlowStore>
let wrapper: VueWrapper

beforeEach(() => {
  setActivePinia(createPinia())
  store = useFlowStore()
  confirm.mockClear()
})

afterEach(() => wrapper.unmount())

function documentCell(overrides: Partial<CellSummary>) {
  store.cells = [
    {
      slug: 'train',
      state: 'synced',
      primary: null,
      kinds: {},
      consumes: {},
      cost_seconds: 1.5,
      causes: [],
      reused: false,
      changed_step: 1,
      order: '1',
      mat_id: null,
      ...overrides,
    },
  ]
  wrapper = mount(NotebookBaseView, {
    global: {
      stubs: { NotebookCode: true, NotebookOutput: true, NotebookLogs: true, NotebookNote: true },
    },
  })
}

describe('notebook sheet', () => {
  it('opens the primary output first, keeps the chosen tab on refresh and falls back when removed', async () => {
    documentCell({ kinds: { model: 'model', scores: 'metric' }, primary: 'scores' })
    const tabs = wrapper.findAll('[role="tab"]')
    expect(tabs.map((tab) => tab.text())).toEqual(['Scores', 'Model'])
    expect(wrapper.getComponent(NotebookOutput).props('name')).toBe('scores')
    await tabs[1]!.trigger('click')
    store.cells[0]!.mat_id = 'next'
    await wrapper.vm.$nextTick()
    expect(wrapper.getComponent(NotebookOutput).props('name')).toBe('model')
    store.cells[0]!.kinds = { scores: 'metric' }
    await wrapper.vm.$nextTick()
    expect(wrapper.find('[role="tab"]').exists()).toBe(false)
    expect(wrapper.text()).toContain('Scores')
    expect(wrapper.getComponent(NotebookOutput).props('name')).toBe('scores')
  })

  it('shows code immediately and loads logs only when opened', async () => {
    documentCell({})
    expect(wrapper.find('notebook-code-stub').exists()).toBe(true)
    expect(wrapper.find('footer').exists()).toBe(false)
    expect(wrapper.find('notebook-logs-stub').exists()).toBe(false)
    await wrapper.get('button[aria-expanded="false"]').trigger('click')
    expect(wrapper.find('notebook-logs-stub').exists()).toBe(true)
    expect(wrapper.text()).toContain('Hide logs')
    expect(store.selectedCellId).toBe('train')
    await wrapper.get('button[aria-expanded="true"]').trigger('click')
    expect(wrapper.find('notebook-logs-stub').exists()).toBe(false)
  })

  it('keeps the note visible when opening and hiding its source', async () => {
    documentCell({ note: true })
    expect(wrapper.text()).toContain('Edit source')
    expect(wrapper.find('notebook-code-stub').exists()).toBe(false)
    await wrapper.get('button[aria-expanded="false"]').trigger('click')
    expect(wrapper.find('notebook-note-stub').exists()).toBe(true)
    expect(wrapper.find('notebook-code-stub').exists()).toBe(true)
    expect(wrapper.text()).toContain('Hide source')
    await wrapper.get('button[aria-expanded="true"]').trigger('click')
    expect(wrapper.find('notebook-code-stub').exists()).toBe(false)
  })

  it('does not request a missing result and keeps Run out of the state row', () => {
    documentCell({ state: 'unmaterialized', kinds: { result: 'metric' } })
    expect(wrapper.text()).toContain('No result yet: run the cell to see it here')
    expect(wrapper.findComponent(NotebookOutput).exists()).toBe(false)
    expect(wrapper.get('footer').text()).toContain('Not run')
    expect(wrapper.find('footer button').exists()).toBe(false)
  })

  it('keeps the contextual menu in order without toolbar actions', () => {
    documentCell({ kinds: { run: 'experiment' } })
    const items = wrapper.getComponent(Menu).props('model')!
    expect(
      items
        .filter(
          (item) =>
            !item.separator &&
            (typeof item.visible === 'function' ? item.visible() : item.visible !== false),
        )
        .map((item) => item.label),
    ).toEqual([
      'Expand',
      'Rename',
      'Add cell downstream',
      'Send to agent',
      'Open in Experiments',
      'Upload to LUML',
      'Download',
    ])
  })
})

describe('notebook toolbar', () => {
  beforeEach(() => {
    wrapper = mount(NotebookToolbar, {
      props: { notebook: true },
      global: { stubs: { NotebookCellCreator: true } },
    })
  })

  it('allows opening the canvas without selecting a cell', async () => {
    const switchView = vi.spyOn(store, 'setViewMode').mockResolvedValue(true)
    for (const label of ['Run cell', 'Duplicate cell', 'Copy code', 'Delete from this lane']) {
      expect(wrapper.get(`button[aria-label="${label}"]`).attributes('disabled')).toBeDefined()
    }
    await wrapper.get('[aria-label="Go to Canvas"]').trigger('click')
    expect(switchView).toHaveBeenCalledWith('canvas')
    expect(store.selectedCellId).toBeNull()
  })

  it('confirms deletion for the selected cell and keeps the original target', async () => {
    const remove = vi.spyOn(store, 'deleteCell').mockResolvedValue()
    store.selectCell('train')
    await wrapper.vm.$nextTick()
    await wrapper.get('[aria-label="Delete from this lane"]').trigger('click')
    expect(remove).not.toHaveBeenCalled()
    const options = confirm.mock.calls[0]![0]
    expect(options.header).toBe('Delete cell from this lane?')
    store.selectCell('score')
    await options.accept()
    expect(remove).toHaveBeenCalledWith('train')
  })

  it('keeps selection on switching and disables Run while running', async () => {
    vi.spyOn(store, 'setViewMode').mockResolvedValue(true)
    store.selectCell('train')
    store.runningCells.add('train')
    await wrapper.vm.$nextTick()
    expect(wrapper.get('[aria-label="Run cell"]').attributes('disabled')).toBeDefined()
    await wrapper.get('[aria-label="Go to Canvas"]').trigger('click')
    await flushPromises()
    expect(store.selectedCellId).toBe('train')
  })
})
