import { afterEach, beforeEach, describe, expect, it, vi } from 'vitest'
import { mount, type VueWrapper } from '@vue/test-utils'
import { createPinia, setActivePinia } from 'pinia'
import PrimeVue from 'primevue/config'
import Tooltip from 'primevue/tooltip'

import type { PreviewBlock } from '@/api/slices/workspace/workspace.interface'

const { download, downloadImage, plot } = vi.hoisted(() => ({
  download: vi.fn(),
  downloadImage: vi.fn(),
  plot: vi.fn(),
}))
vi.mock('@/hooks/useDownload', () => ({ useDownload: () => ({ download }) }))
vi.mock('@/plotly/plotly', async (original) => ({
  ...(await original<typeof import('@/plotly/plotly')>()),
  loadPlotly: async () => ({ newPlot: plot, react: plot, purge: vi.fn(), downloadImage }),
}))

vi.mock('@/api/slices/workspace/workspace.api', () => ({ workspaceApi: {} }))
vi.mock('primevue', async (importOriginal) => ({
  ...(await importOriginal<typeof import('primevue')>()),
  useToast: () => ({ add: () => {} }),
}))

import {
  COMPACT_KV_ROWS,
  previewSections,
} from '@/components/notebooks/cell/preview/preview.helpers'
import CellPreviewBlocks from '@/components/notebooks/cell/preview/CellPreviewBlocks.vue'
import CellOutputTabContent from '@/components/notebooks/cell/preview/CellOutputTabContent.vue'
import { useFlowStore } from '@/store/flow'
import { settle } from './fakes'

const heading = (text: string): PreviewBlock => ({ block: 'markdown', text: `**${text}**` })
const kv = (entries: Record<string, string | number>): PreviewBlock => ({ block: 'kv', entries })
const series = (name: string): PreviewBlock => ({
  block: 'series',
  name,
  points: [
    [0, 1],
    [1, 2],
  ],
  total_points: 2,
})

const PARAMS = Object.fromEntries(
  Array.from({ length: 12 }, (_, at) => [`param_${at}`, at % 2 ? 'balanced' : 'sqrt']),
)

describe('reading a preview as sections', () => {
  it('puts each heading on the block it introduces', () => {
    const sections = previewSections([
      heading('params'),
      kv({ model: 'SVC', kernel: 'rbf' }),
      heading('metrics'),
      kv({ accuracy: 0.97, f1: 0.98 }),
    ])
    expect(sections.map((section) => [section.kind, section.title])).toEqual([
      ['kv', 'params'],
      ['bars', 'metrics'],
    ])
  })

  it('draws series logged side by side as one chart', () => {
    const sections = previewSections([
      heading('loss'),
      series('train'),
      series('test'),
      kv({ a: 'x' }),
    ])
    expect(sections).toHaveLength(2)
    expect(sections[0]).toMatchObject({ kind: 'lines', title: 'loss' })
    expect(sections[0]?.kind === 'lines' && sections[0].series.map((line) => line.name)).toEqual([
      'train',
      'test',
    ])
  })

  it('keeps a lone value and a mixed list as a list, not a chart', () => {
    expect(previewSections([kv({ auc: 0.9 })])[0]?.kind).toBe('kv')
    expect(previewSections([kv({ auc: 0.9, model: 'SVC' })])[0]?.kind).toBe('kv')
  })

  it('keeps a heading nothing followed as text', () => {
    expect(previewSections([heading('notes')])).toEqual([
      { kind: 'markdown', title: null, block: { block: 'markdown', text: '**notes**' } },
    ])
  })
})

describe('the preview on a card', () => {
  const mounted: VueWrapper[] = []
  let store: ReturnType<typeof useFlowStore>

  function preview(blocks: PreviewBlock[], compact = true): VueWrapper {
    const wrapper = mount(CellPreviewBlocks, {
      props: { blocks, truncated: false, compact, slug: 'evaluate' },
      attachTo: document.body,
      global: {
        plugins: [PrimeVue],
        directives: { tooltip: Tooltip },
        stubs: {
          CellChart: {
            props: ['section', 'hidden'],
            template: `<div class="chart-stub" :data-hidden="[...hidden].join(',')" />`,
          },
        },
      },
    })
    mounted.push(wrapper)
    return wrapper
  }

  beforeEach(() => {
    setActivePinia(createPinia())
    store = useFlowStore()
  })

  afterEach(() => {
    for (const wrapper of mounted.splice(0)) wrapper.unmount()
    localStorage.clear()
    sessionStorage.clear()
    plot.mockClear()
  })

  it('cuts a long list short beside a chart, and expands the cell on demand', async () => {
    const wrapper = preview([heading('params'), kv(PARAMS), heading('metrics'), kv({ a: 1, b: 2 })])
    expect(wrapper.findAll('.kv-name')).toHaveLength(COMPACT_KV_ROWS)

    await wrapper.find('[aria-label="Expand"]').trigger('click')
    expect(store.expandedCellId).toBe('evaluate')
  })

  it('shows the whole list when no chart shares the card, or off the canvas', () => {
    expect(preview([heading('params'), kv(PARAMS)]).findAll('.kv-name')).toHaveLength(12)
    expect(preview([kv(PARAMS), kv({ a: 1, b: 2 })], false).findAll('.kv-name')).toHaveLength(12)
    expect(
      preview([heading('params'), kv(PARAMS)])
        .find('[aria-label="Expand"]')
        .exists(),
    ).toBe(false)
  })

  it('leaves out the metrics switched off, once applied', async () => {
    const wrapper = preview([heading('metrics'), kv({ accuracy: 0.9, f1: 0.8, auc: 0.95 })])
    const hidden = () => wrapper.find('.chart-stub').attributes('data-hidden')
    expect(hidden()).toBe('')

    await wrapper.find('[aria-label="Choose metrics"]').trigger('click')
    await settle()
    expect(
      [...document.body.querySelectorAll('.filter-name')].map((name) => name.textContent),
    ).toEqual(['accuracy', 'f1', 'auc'])

    document.body.querySelectorAll<HTMLInputElement>('.filter-row input')[1]?.click()
    await settle()
    expect(hidden()).toBe('')

    const apply = [...document.body.querySelectorAll('button')].find(
      (button) => button.textContent?.trim() === 'Apply',
    )
    apply?.click()
    await settle()
    expect(hidden()).toBe('1')
  })

  it.each([
    { blocks: [series('train'), series('test')], trace: 1, label: 'test: 2' },
    { blocks: [kv({ precision: 1, recall: 2 })], trace: 0, label: 'recall: 2' },
  ])(
    'colours the hover bubble for $label with the point colour',
    async ({ blocks, trace, label }) => {
      document.body.style.setProperty('--p-charts-color-2', '#123456')
      const handlers = new Map()
      plot.mockImplementationOnce((node) => {
        node.on = (event: string, handler: () => void) => handlers.set(event, handler)
      })
      const wrapper = mount(CellPreviewBlocks, { props: { blocks, truncated: false } })
      mounted.push(wrapper)
      await settle()
      document.body.style.removeProperty('--p-charts-color-2')
      const data = plot.mock.calls[0]![1][trace]
      expect(data.hoverinfo).toBe('none')
      const axis = { _offset: 0, d2p: () => 50 }
      handlers.get('plotly_hover')({
        points: [
          {
            data,
            pointNumber: 1,
            x: data.x[1],
            y: data.y[1],
            xaxis: axis,
            yaxis: axis,
            bbox: { x0: 40, x1: 60 },
          },
        ],
      })
      await settle()
      const bubble = wrapper.get('[role="tooltip"]')
      expect(bubble.text()).toBe(label)
      expect(bubble.get('b').text()).toBe(label.split(':')[0])
      expect(bubble.attributes('style')).toContain('#123456')
      handlers.get('plotly_unhover')()
      await settle()
      expect(wrapper.find('[role="tooltip"]').exists()).toBe(false)
    },
  )

  it('shares the group axis and smoothing across copied curves and restores them on reopen', async () => {
    const key = 'luml.experiments.view.g1'
    localStorage.setItem(key, JSON.stringify({ folded: ['train'], smoothing: 0.5, xAxis: 'time' }))
    const open = () => {
      const wrapper = mount(CellOutputTabContent, {
        props: {
          content: {
            status: 'ready',
            blocks: [series('loss'), heading('validation'), series('accuracy')],
            truncated: false,
            tracker: {
              id: 'run',
              group_id: 'g1',
              group: 'training',
              state: 'ok',
              url: '/experiments/g1/run',
              store: 'local',
              tags: [],
              sentence: '',
              recorded_step: 2,
            },
          },
        },
      })
      mounted.push(wrapper)
      return wrapper
    }
    const first = open()
    const second = open()
    await settle()
    const message = 'No time was logged for this metric. Switch the X axis to Step to see it.'
    expect(first.text().split(message)).toHaveLength(3)
    expect(plot).not.toHaveBeenCalled()

    first.getComponent({ name: 'Select' }).vm.$emit('update:modelValue', 'step')
    await settle()
    expect(second.text()).not.toContain(message)
    for (const name of ['loss', 'accuracy']) {
      expect(plot).toHaveBeenCalledWith(
        expect.anything(),
        expect.arrayContaining([expect.objectContaining({ name, x: [0, 1], y: [1, 1.5] })]),
        expect.anything(),
        expect.anything(),
      )
    }
    second.getComponent({ name: 'Slider' }).vm.$emit('update:modelValue', 75)
    await settle()
    expect(JSON.parse(localStorage.getItem(key)!)).toMatchObject({
      folded: ['train'],
      smoothing: 0.75,
    })
    plot.mockClear()
    const reopened = open()
    await settle()
    expect(plot).toHaveBeenLastCalledWith(
      expect.anything(),
      expect.arrayContaining([expect.objectContaining({ y: [1, 1.25] })]),
      expect.anything(),
      expect.anything(),
    )
    reopened.getComponent({ name: 'Select' }).vm.$emit('update:modelValue', 'time')
    await settle()
    expect(open().text()).toContain(message)
  })

  it('exports only copied line data from the selected section without layout actions', async () => {
    const wrapper = mount(CellPreviewBlocks, {
      props: {
        blocks: [series('a'), heading('validation'), series('loss,"val"'), kv({ a: 1, b: 2 })],
        truncated: false,
      },
      global: { stubs: { teleport: true } },
    })
    mounted.push(wrapper)
    const menus = wrapper.findAll('[aria-label="Panel menu"]')
    expect(menus).toHaveLength(2)
    for (const format of ['PNG', 'SVG', 'CSV']) {
      await menus[1]!.trigger('click')
      await settle()
      const items = wrapper.findAll('[role="menuitem"] a')
      expect(items.map((i) => i.text())).toEqual(['Export PNG', 'Export SVG', 'Export CSV'])
      await items.find((i) => i.text() === 'Export ' + format)!.trigger('click')
      await settle()
      if (format !== 'CSV')
        expect(downloadImage).toHaveBeenLastCalledWith(
          expect.objectContaining({
            data: [expect.objectContaining({ name: 'loss,"val"', x: [0, 1], y: [1, 2] })],
          }),
          expect.objectContaining({ format: format.toLowerCase(), filename: 'validation' }),
        )
    }
    expect(download).toHaveBeenCalledWith(
      'metric,step,value\n"loss,""val""",0,1\n"loss,""val""",1,2',
      'validation.csv',
      'text/csv',
    )
  })

  it('offers no filter on a chart of one metric', () => {
    const wrapper = preview([series('loss')])
    expect(wrapper.find('[aria-label="Choose metrics"]').exists()).toBe(false)
  })
})
