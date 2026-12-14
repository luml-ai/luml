import { mount } from '@vue/test-utils'
import { beforeEach, expect, it, vi } from 'vitest'
import { LuiPaginator } from '@luml/lui'
import DatasetDataTable from '../DatasetDataTable.vue'

const store = vi.hoisted(() => ({
  currentPage: 1,
  rowsPerPage: 2,
  selectedSplit: { num_rows: 3 },
  tableColumns: ['result'],
  tableRows: [{ result: { ok: true } }],
  loading: false,
  setCurrentPage: vi.fn(),
}))
vi.mock('@/stores/datasets', () => ({ useDatasetsStore: () => store }))

function mountTable() {
  return mount(DatasetDataTable, {
    global: {
      directives: { tooltip: {} },
      stubs: {
        LuiVirtualList: {
          props: ['items'],
          template:
            '<div><slot name="item" v-for="(item,index) in items" :item="item" :index="index" /></div>',
        },
      },
    },
  })
}

beforeEach(() => {
  store.loading = false
})

it('displays the final partial page and requests the selected chunk', async () => {
  const wrapper = mountTable()
  expect(wrapper.get('[role="columnheader"]').text()).toBe('result')
  expect(wrapper.get('[role="cell"]').text()).toBe('{"ok":true}')
  expect(wrapper.text()).toContain('Show 3-3 of 3')
  expect(wrapper.getComponent(LuiPaginator).props('first')).toBe(2)
  await wrapper.getComponent(LuiPaginator).get('button').trigger('click')
  expect(store.setCurrentPage).toHaveBeenCalledWith(0)
  wrapper.unmount()
})

it('keeps the previous data visible while loading another chunk', () => {
  store.loading = true
  const wrapper = mountTable()
  expect(wrapper.get('[role="table"]').attributes('aria-busy')).toBe('true')
  expect(wrapper.find('[role="progressbar"]').exists()).toBe(true)
  expect(wrapper.get('[role="cell"]').text()).toBe('{"ok":true}')
  wrapper.unmount()
})
