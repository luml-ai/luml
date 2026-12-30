import { beforeEach, describe, expect, it, vi } from 'vitest'
import { mount } from '@vue/test-utils'
import { createPinia, setActivePinia } from 'pinia'
import PrimeVue from 'primevue/config'

import type { TableBlock } from '@/api/slices/workspace/workspace.interface'

const assetPage = vi.hoisted(() => vi.fn())
vi.mock('@/api/slices/workspace/workspace.api', () => ({ workspaceApi: { assetPage } }))
vi.mock('primevue/usetoast', () => ({ useToast: () => ({ add: () => {} }) }))
vi.mock('primevue', async (importOriginal) => ({
  ...(await importOriginal<typeof import('primevue')>()),
  useToast: () => ({ add: () => {} }),
}))

import CellTableBlock from '@/components/notebooks/cell/preview/CellTableBlock.vue'
import { settle } from './fakes'

const preview: TableBlock = {
  block: 'table',
  columns: ['id', 'words'],
  dtypes: ['', ''],
  rows: [
    ['a', 1],
    ['b', 2],
  ],
  total_rows: 5,
} as unknown as TableBlock

function mountTable(props: Record<string, unknown> = { slug: 'articles', output: 'articles' }) {
  return mount(CellTableBlock, {
    props: { block: preview, ...props },
    global: { plugins: [PrimeVue] },
  })
}

function button(wrapper: ReturnType<typeof mountTable>) {
  return wrapper.findAll('button').find((found) => found.text().includes('Show more rows'))
}

beforeEach(() => {
  setActivePinia(createPinia())
  assetPage.mockReset()
})

describe('a table output longer than its preview', () => {
  it('shows JSON and the full text of clipped values without losing false or zero', () => {
    const value = 'a very long value '.repeat(30)
    const wrapper = mountTable({
      block: {
        ...preview,
        rows: [
          [{ text: value }, null],
          [false, 0],
          [[1, 2], value],
        ],
      },
    })
    const cells = wrapper.findAll('tbody td')
    expect(cells.map((cell) => cell.text())).toEqual([
      JSON.stringify({ text: value }),
      '',
      'false',
      '0',
      '[1,2]',
      value.trim(),
    ])
    expect(cells[5]!.get('[title]').attributes('title')).toBe(value)
  })

  it('gets unclipped tooltip text on hover without appending the preview twice', async () => {
    const full = 'description '.repeat(30)
    const wrapper = mountTable({
      slug: 'articles',
      output: 'articles',
      block: { ...preview, rows: [['a', full.slice(0, 119) + '…']] },
    })
    expect(assetPage).not.toHaveBeenCalled()
    assetPage.mockResolvedValueOnce({ page: { columns: ['words', 'id'], rows: [[full, 'a']] } })
    await wrapper.findAll('td [title]')[1]!.trigger('mouseenter')
    await settle()
    expect(assetPage).toHaveBeenCalledWith('articles.articles', 0, 1, undefined, undefined)
    expect(wrapper.findAll('td [title]')[1]!.attributes('title')).toBe(full)
    expect(wrapper.text()).toContain('1 of 5 rows')
  })

  it('offers the rest and appends it, matching columns by name', async () => {
    assetPage.mockResolvedValueOnce({
      page: {
        columns: ['words', 'id'],
        dtypes: ['', ''],
        rows: [
          [3, 'c'],
          [4, 'd'],
          [5, 'e'],
        ],
        offset: 2,
        total_rows: 5,
        total_columns: 2,
      },
    })
    const wrapper = mountTable()
    expect(wrapper.text()).toContain('2 of 5 rows')

    await button(wrapper)!.trigger('click')
    await settle()

    expect(assetPage).toHaveBeenCalledWith('articles.articles', 2, 100, undefined, undefined)
    expect(wrapper.text()).toContain('5 of 5 rows')
    expect(wrapper.findAll('tbody tr').map((row) => row.text())).toEqual([
      'a1',
      'b2',
      'c3',
      'd4',
      'e5',
    ])
    expect(button(wrapper)).toBeUndefined()
  })

  it('offers nothing when it cannot say which output it shows', () => {
    expect(button(mountTable({}))).toBeUndefined()
  })
})

describe('a table filling a resized card', () => {
  it('fetches another 100 rows each time all loaded rows fit, stopping at overflow', async () => {
    const page = Array.from({ length: 100 }, (_, index) => [index, 0])
    assetPage.mockResolvedValue({ page: { columns: preview.columns, rows: page } })
    const wrapper = mount(CellTableBlock, {
      props: {
        slug: 'articles',
        output: 'articles',
        block: { ...preview, rows: page, total_rows: 1000 },
      },
      global: {
        stubs: {
          DataTable: {
            props: ['value'],
            template:
              '<div class="p-datatable-table-container"><table><tbody><tr v-for="row in value" /></tbody></table></div>',
          },
        },
      },
    })
    const viewport = wrapper.get('.p-datatable-table-container').element
    Object.defineProperties(viewport, {
      clientHeight: { value: 33 + 200 * 47 },
      scrollHeight: { get: () => 33 + 47 * viewport.querySelectorAll('tbody tr').length },
    })
    expect(assetPage).not.toHaveBeenCalled()
    await wrapper.setProps({ fill: true })
    await settle()
    expect(assetPage.mock.calls.map(([, offset, limit]) => [offset, limit])).toEqual([
      [100, 100],
      [200, 100],
    ])
    expect(wrapper.text()).toContain('300 of 1000 rows')
    wrapper.unmount()
  })

  it('does not loop on a failed or empty page and still allows manual retries', async () => {
    const wrapper = mountTable()
    const viewport = wrapper.get('.p-datatable-table-container').element
    Object.defineProperty(viewport, 'clientHeight', { value: 600 })
    assetPage.mockRejectedValueOnce(new Error('page unavailable'))
    await wrapper.setProps({ fill: true })
    await settle()
    expect(assetPage).toHaveBeenCalledTimes(1)
    assetPage.mockResolvedValueOnce({ page: { columns: preview.columns, rows: [] } })
    await button(wrapper)!.trigger('click')
    await settle()
    expect(assetPage).toHaveBeenCalledTimes(2)
    expect(wrapper.text()).toContain('2 of 5 rows')
    assetPage.mockResolvedValueOnce({ page: { columns: preview.columns, rows: [[3], [4], [5]] } })
    await button(wrapper)!.trigger('click')
    await settle()
    expect(wrapper.text()).toContain('5 of 5 rows')
    expect(button(wrapper)).toBeUndefined()
    expect((viewport as HTMLElement).style.maxHeight).toBe('none')
    await wrapper.setProps({ fill: false })
    expect((viewport as HTMLElement).style.maxHeight).toBe('315px')
    wrapper.unmount()
  })
})
