import { beforeEach, describe, expect, it, vi } from 'vitest'
import { mount } from '@vue/test-utils'
import { createPinia, setActivePinia } from 'pinia'
import PrimeVue from 'primevue/config'
import Tooltip from 'primevue/tooltip'
import { h } from 'vue'

import type { CellStaleState, CellSummary } from '@/api/slices/workspace/workspace.interface'
import type {
  CellHeaderMenuItem,
  NotebookCellHeaderProps,
} from '@/components/notebooks/cell/cell.interface'

vi.mock('@/api/slices/workspace/workspace.api', () => ({ workspaceApi: {} }))
vi.mock('primevue', async (importOriginal) => ({
  ...(await importOriginal<typeof import('primevue')>()),
  useToast: () => ({ add: () => undefined }),
  useConfirm: () => ({ require: () => undefined }),
}))

import NotebookCellHeader from '@/components/notebooks/cell/NotebookCellHeader.vue'
import NotebookAccordionModels from '@/components/notebooks/sidebar-accordion/NotebookAccordionModels.vue'
import { useFlowStore } from '@/store/flow'
import { useAuthStore } from '@/store/auth'
import { settle } from './fakes'

function cell(slug: string, state: CellStaleState, kinds: Record<string, string>): CellSummary {
  return {
    slug,
    state,
    primary: Object.keys(kinds)[0] ?? null,
    kinds,
    consumes: {},
    cost_seconds: null,
    causes: [],
    reused: false,
    changed_step: 1,
    order: slug,
    mat_id: null,
  }
}

// A stand-in icon typed from the prop itself, so the spec does not pin an icon package.
const IconStub: NotebookCellHeaderProps['icon'] = () => h('svg')

const MenuStub = { name: 'Menu', props: ['model'], template: '<div />' }

function menuOf(summary: CellSummary): CellHeaderMenuItem[] {
  const wrapper = mount(NotebookCellHeader, {
    props: { title: summary.slug, icon: IconStub, costSeconds: null, cell: summary },
    global: { plugins: [PrimeVue], directives: { tooltip: Tooltip }, stubs: { Menu: MenuStub } },
  })
  return wrapper.findComponent({ name: 'Menu' }).props('model') as CellHeaderMenuItem[]
}

function uploadOffered(summary: CellSummary): boolean {
  const upload = menuOf(summary).find((item) => item.label === 'Upload to LUML')
  if (!upload) return false
  return typeof upload.visible === 'function' ? upload.visible() : upload.visible !== false
}

describe('uploading a model cell to LUML', () => {
  beforeEach(() => setActivePinia(createPinia()))

  it('is offered for a model the last run stored', () => {
    expect(uploadOffered(cell('fit', 'synced', { model: 'model' }))).toBe(true)
    expect(uploadOffered(cell('fit', 'unsynced', { model: 'model' }))).toBe(true)
  })

  it('is not offered for a model cell whose run failed', () => {
    expect(uploadOffered(cell('fit', 'failed', { model: 'model' }))).toBe(false)
  })

  it('is not offered for a model cell that never ran', () => {
    expect(uploadOffered(cell('fit', 'unmaterialized', { model: 'model' }))).toBe(false)
  })

  it("sends a failed cell's experiment without its missing model", async () => {
    const flowStore = useFlowStore()
    const authStore = useAuthStore()
    vi.spyOn(flowStore, 'fetchAssetPreview').mockResolvedValue({
      tracker: { state: 'ok', id: 'exp-1' },
    } as Awaited<ReturnType<typeof flowStore.fetchAssetPreview>>)
    vi.spyOn(authStore, 'ensureAuth').mockResolvedValue(true)
    const setTarget = vi.spyOn(flowStore, 'setUploadExperimentTarget')
    const summary = cell('train', 'failed', { run: 'experiment', model: 'model' })

    expect(uploadOffered(summary)).toBe(true)
    const upload = menuOf(summary).find((item) => item.label === 'Upload to LUML')
    upload?.command?.({} as never)
    await settle()

    expect(setTarget).toHaveBeenCalledWith({
      slug: 'train',
      output: 'run',
      experimentId: 'exp-1',
      models: [],
    })
  })

  it("sends a stored cell's experiment with its model", async () => {
    const flowStore = useFlowStore()
    const authStore = useAuthStore()
    vi.spyOn(flowStore, 'fetchAssetPreview').mockResolvedValue({
      tracker: { state: 'ok', id: 'exp-1' },
    } as Awaited<ReturnType<typeof flowStore.fetchAssetPreview>>)
    vi.spyOn(authStore, 'ensureAuth').mockResolvedValue(true)
    const setTarget = vi.spyOn(flowStore, 'setUploadExperimentTarget')
    const summary = cell('train', 'synced', { run: 'experiment', model: 'model' })

    menuOf(summary)
      .find((item) => item.label === 'Upload to LUML')
      ?.command?.({} as never)
    await settle()

    expect(setTarget).toHaveBeenCalledWith(expect.objectContaining({ models: ['model'] }))
  })
})

describe('the Models panel', () => {
  beforeEach(() => setActivePinia(createPinia()))

  it('marks the model cells that have no stored model', () => {
    const flowStore = useFlowStore()
    flowStore.cells = [
      cell('stored', 'synced', { model: 'model' }),
      cell('broken', 'failed', { model: 'model' }),
      cell('fresh', 'unmaterialized', { model: 'model' }),
    ]

    const wrapper = mount(NotebookAccordionModels, {
      global: { plugins: [PrimeVue], directives: { tooltip: Tooltip, 'overflow-tooltip': {} } },
    })
    const rows = wrapper.findAll('.item').map((row) => row.text().replace(/\s+/g, ' '))

    expect(rows.sort()).toEqual(['broken failed', 'fresh unmaterialized', 'stored'])
  })
})
