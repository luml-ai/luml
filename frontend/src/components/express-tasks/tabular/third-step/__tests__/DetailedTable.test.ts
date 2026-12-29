import { mount } from '@vue/test-utils'
import { expect, it } from 'vitest'
import DetailedTable from '../DetailedTable.vue'

it('shows prediction labels and results in both compact and expanded views', async () => {
  const wrapper = mount(DetailedTable, {
    props: { values: [{ feature: 12, '<=PREDICTED=>': 0 }], isTrainMode: false },
    global: {
      directives: { tooltip: {} },
      stubs: {
        LuiDialog: { props: ['visible'], template: '<div v-if="visible"><slot /></div>' },
        LuiVirtualList: {
          props: ['items'],
          template: '<div><slot name="item" :item="items[0]" :index="0" /></div>',
        },
      },
    },
  })
  expect(wrapper.findAll('[role="table"]')).toHaveLength(1)
  await wrapper.get('[aria-label="Expand detailed view"]').trigger('click')
  const tables = wrapper.findAll('[role="table"]')
  expect(tables).toHaveLength(2)
  for (const table of tables) {
    expect(table.get('[aria-label="Prediction"]').text()).toBe('Prediction')
    expect(table.findAll('[role="columnheader"]').map((cell) => cell.text())).toEqual([
      'feature',
      'Prediction',
    ])
    expect(table.findAll('[role="cell"]').map((cell) => cell.text())).toEqual(['12', '0'])
  }
  wrapper.unmount()
})
