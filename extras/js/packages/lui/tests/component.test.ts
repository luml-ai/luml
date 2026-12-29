// @vitest-environment jsdom
import { enableAutoUnmount, mount } from '@vue/test-utils'
import { afterEach, beforeEach, expect, it, vi } from 'vitest'
import { nextTick, reactive } from 'vue'
import { LuiTable, type TableRow } from '../src'

enableAutoUnmount(afterEach)
beforeEach(() => {
  vi.stubGlobal(
    'ResizeObserver',
    class {
      observe(): void {}
      unobserve(): void {}
      disconnect(): void {}
    },
  )
  vi.spyOn(HTMLElement.prototype, 'clientHeight', 'get').mockReturnValue(220)
  vi.spyOn(HTMLElement.prototype, 'clientWidth', 'get').mockReturnValue(640)
  vi.spyOn(HTMLCanvasElement.prototype, 'getContext').mockReturnValue(null)
})
afterEach(() => {
  vi.restoreAllMocks()
  vi.unstubAllGlobals()
})

const columns = [
  { key: 'id', label: 'ID', span: true },
  { key: 'score.a', label: 'Score', group: 'Scores', sortable: true },
]
const rows = [
  { id: 'a', 'score.a': 4 },
  { id: 'a', 'score.a': 2 },
  { id: 'b', 'score.a': 1 },
]

it('updates pinned columns, their divider and subheaders from zero through all columns', async () => {
  const wrapper = mount(LuiTable, {
    props: { name: 'pins', columns, rows, groupBy: 'id' },
    slots: { subheader: 'summary' },
  })
  await nextTick()
  expect(wrapper.findAll('tr.data').map((row) => row.attributes('data-index'))).toEqual([
    '0',
    '1',
    '2',
  ])
  expect(wrapper.findAll('th[scope="col"].pinned')).toHaveLength(1)
  await wrapper.setProps({ pinnedColumns: 0 })
  expect(wrapper.findAll('.pinned')).toHaveLength(0)
  expect(wrapper.findAll('td').map((cell) => cell.text())).toEqual(['a', '4', '2', 'b', '1'])
  await wrapper.setProps({ pinnedColumns: 5 })
  for (const header of wrapper.findAll('thead tr')) {
    expect(header.findAll('.pinned')).toHaveLength(2)
    expect(header.findAll('.divider')).toHaveLength(1)
    expect(header.get('.divider').element).toBe(header.element.lastElementChild)
  }
  expect(wrapper.findAll('td.pinned')).toHaveLength(5)
  expect(wrapper.findAll('td.divider').map((cell) => cell.text())).toEqual(['4', '2', '1'])
  await wrapper.setProps({ pinnedColumns: -1 })
  expect(wrapper.findAll('.pinned')).toHaveLength(0)
})

it('reports sorting without reordering data and uses the caller’s sort state', async () => {
  const wrapper = mount(LuiTable, { props: { name: 'results', columns, rows, groupBy: 'id' } })
  await nextTick()
  await wrapper.get('th button').trigger('click')
  expect(wrapper.emitted('sort')).toEqual([[{ key: 'score.a', direction: 'asc' }]])
  expect(wrapper.findAll('td').map((cell) => cell.text())).toEqual(['a', '4', '2', 'b', '1'])
  await wrapper.setProps({ sort: { key: 'score.a', direction: 'asc' } })
  await wrapper.get('th button').trigger('click')
  expect(wrapper.emitted('sort')?.[1]).toEqual([{ key: 'score.a', direction: 'desc' }])
})

it('updates spans as a page is appended and handles clearing the results', async () => {
  const data = reactive<TableRow[]>([])
  const wrapper = mount(LuiTable, {
    props: { name: 'results', columns, rows: data, groupBy: 'id', hasMore: true, loading: true },
    slots: { empty: 'No rows' },
  })
  await nextTick()
  expect(wrapper.text()).toContain('No rows')
  data.push(rows[0])
  await nextTick()
  expect(wrapper.emitted('loadMore')).toBeUndefined()
  await wrapper.setProps({ loading: false })
  expect(wrapper.emitted('loadMore')).toHaveLength(1)
  data.push(...rows.slice(1))
  await wrapper.setProps({ hasMore: false })
  expect(wrapper.get('td').attributes('rowspan')).toBe('2')
  expect(wrapper.emitted('loadMore')).toHaveLength(1)
  await wrapper.setProps({ rows: [], columns: [] })
  expect(wrapper.text()).toContain('No rows')
  expect(wrapper.findAll('td')).toHaveLength(0)
})

it('can render and fit columns when browser storage is blocked', async () => {
  vi.spyOn(Storage.prototype, 'getItem').mockImplementation(() => {
    throw new Error('blocked')
  })
  vi.spyOn(Storage.prototype, 'setItem').mockImplementation(() => {
    throw new Error('blocked')
  })
  const wrapper = mount(LuiTable, { props: { name: 'private', columns, rows } })
  await nextTick()
  await wrapper.get('[role="separator"]').trigger('dblclick')
  expect(wrapper.findAll('td').map((cell) => cell.text())).toEqual(['a', '4', 'a', '2', 'b', '1'])
})

it('remembers widths by table name and column key across column changes', async () => {
  const wrapper = mount(LuiTable, { props: { name: 'first', columns, rows } })
  await nextTick()
  const original = wrapper.get('col').attributes('style')
  await wrapper.get('[role="separator"]').trigger('dblclick')
  const fitted = wrapper.get('col').attributes('style')
  expect(fitted).not.toBe(original)
  await wrapper.setProps({ name: 'second' })
  expect(wrapper.get('col').attributes('style')).toBe(original)
  await wrapper.setProps({ name: 'first', columns: [...columns].reverse() })
  expect(wrapper.findAll('col')[1].attributes('style')).toBe(fitted)
})

it('places details under the selected row and removes them when collapsed', async () => {
  const wrapper = mount(LuiTable, {
    props: { name: 'layers', columns, rows, expandedRow: 1 },
    slots: { expansion: 'Distribution' },
  })
  await nextTick()
  expect(
    wrapper.get('tr.expansion').element.previousElementSibling?.getAttribute('data-index'),
  ).toBe('1')
  expect(wrapper.get('tr.expansion td').attributes('colspan')).toBe('2')
  await wrapper.get('tr.data').trigger('click')
  expect(wrapper.emitted('rowClick')).toEqual([[0]])
  await wrapper.setProps({ expandedRow: 0 })
  expect(
    wrapper.get('tr.expansion').element.previousElementSibling?.getAttribute('data-index'),
  ).toBe('0')
  await wrapper.setProps({ expandedRow: undefined })
  expect(wrapper.find('.expansion').exists()).toBe(false)
})
