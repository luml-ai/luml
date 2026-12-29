import { mount } from '@vue/test-utils'
import { defineComponent } from 'vue'
import { afterEach, describe, expect, it, vi } from 'vitest'
import { useDataTable } from '@/hooks/useDataTable'
import { FilterType } from '@/lib/data-table/interfaces'

vi.mock('@luml/lui', () => ({ useToast: () => ({ add: vi.fn() }) }))

const validator = () => ({ size: false, columns: false, rows: false })

async function detectColumnTypes(csv: string) {
  let table: ReturnType<typeof useDataTable> | undefined
  const wrapper = mount(
    defineComponent({
      setup() {
        table = useDataTable(validator)
        return {}
      },
      template: '<div />',
    }),
  )
  const file = { name: 'values.csv', size: csv.length, text: async () => csv } as File

  await table!.onSelectFile(file)
  await vi.waitFor(() => expect(Object.keys(table!.columnTypes.value)).not.toHaveLength(0))

  const columnTypes = { ...table!.columnTypes.value }
  wrapper.unmount()
  return columnTypes
}

describe('useDataTable column types', () => {
  it('detects a numeric column whose first value is zero', async () => {
    const csv = 'count,label\n0,first\n1,second'

    expect(await detectColumnTypes(csv)).toEqual({ count: 'number', label: 'string' })
  })

  it('detects a numeric column whose first value is empty', async () => {
    const csv = 'price,label\n,first\n1.5,second'

    expect(await detectColumnTypes(csv)).toEqual({ price: 'number', label: 'string' })
  })

  it('infers numbers and dates after excluding CSV missing markers', async () => {
    const csv = 'x,day,label\nNA,"<NA>",first\n1.5,2023-01-02,second\nNULL,N/A,third'

    expect(await detectColumnTypes(csv)).toEqual({ x: 'number', day: 'date', label: 'string' })
  })

  it('detects a date column', async () => {
    const csv = 'date,label\n2020-01-01,first\n2020-01-02,second'

    expect(await detectColumnTypes(csv)).toEqual({ date: 'date', label: 'string' })
  })

  it('keeps string columns with numeric-looking values as strings', async () => {
    const csv = 'code,label\n001,first\nSKU-2,second'

    expect(await detectColumnTypes(csv)).toEqual({ code: 'string', label: 'string' })
  })
})

describe('useDataTable state isolation', () => {
  const wrappers: ReturnType<typeof mount>[] = []

  function mountTable() {
    let table: ReturnType<typeof useDataTable> | undefined
    wrappers.push(
      mount(
        defineComponent({
          setup() {
            table = useDataTable(validator)
            return () => null
          },
        }),
      ),
    )
    return table!
  }

  afterEach(() => {
    wrappers.splice(0).forEach((wrapper) => wrapper.unmount())
  })

  it('keeps grouping separate for existing and newly mounted tables', () => {
    const first = mountTable()
    const second = mountTable()

    first.changeGroup('first_column')
    expect(second.getGroup.value).toEqual([])
    expect(mountTable().getGroup.value).toEqual([])

    second.changeGroup('second_column')
    expect(first.getGroup.value).toEqual(['first_column'])
    expect(second.getGroup.value).toEqual(['second_column'])
  })

  it('keeps hidden group values aligned with filtered training rows', async () => {
    const table = mountTable()
    const csv = 'id,site,x,unused,y\n1,a,2,4,0\n2,b,3,5,1'
    await table.onSelectFile({ name: 'data.csv', size: csv.length, text: async () => csv } as File)
    await vi.waitFor(() => expect(table.getTarget.value).toBe('y'))
    table.changeGroup('id')
    table.changeGroup('site')
    table.setTarget('id')
    table.changeGroup('y')
    expect(table.getTarget.value).toBe('y')
    expect(table.getGroup.value).toEqual(['id', 'site'])
    table.setSelectedColumns(['site', 'x', 'y'])
    table.setFilters([{ id: 1, column: 'x', filterType: FilterType.GreaterThan, parameter: '2' }])

    expect(table.viewValues.value).toEqual([{ site: 'b', x: 3, y: 1 }])
    expect(table.getDataForTraining()).toEqual({ id: [2], site: ['b'], x: [3], y: [1] })
  })

  it('keeps adjacent large integer groups distinct after filtering and hiding columns', async () => {
    const table = mountTable()
    const csv = [
      'site,x,unused,y',
      '9007199254740992,1,a,2',
      '"9007199254740993",2,b,4',
      '9007199254740992,3,c,6',
      '-9007199254740993,4,d,8',
      '9007199254740991,5,e,10',
    ].join('\n')
    await table.onSelectFile({ name: 'ids.csv', size: csv.length, text: async () => csv } as File)
    await vi.waitFor(() => expect(table.getTarget.value).toBe('y'))
    table.changeGroup('site')
    table.setSelectedColumns(['x', 'y'])
    table.setFilters([{ id: 1, column: 'x', filterType: FilterType.GreaterThan, parameter: '1' }])

    expect(table.getDataForTraining()).toEqual({
      site: ['9007199254740993', '9007199254740992', '-9007199254740993', 9007199254740991],
      x: [2, 3, 4, 5],
      y: [4, 6, 8, 10],
    })
  })

  it('preserves the effective column order and exact feature and label IDs', async () => {
    const table = mountTable()
    const csv = [
      'amount,2024,2023,site,unused,y',
      'NA,1,9007199254740992,a,0,9007199254740993',
      '2,2,9007199254740993,b,0,9007199254740992',
      '3,3,9007199254740994,c,0,9007199254740994',
    ].join('\n')
    await table.onSelectFile({ name: 'data.csv', size: csv.length, text: async () => csv } as File)
    await vi.waitFor(() => expect(table.getTarget.value).toBe('y'))
    table.changeGroup('site')
    table.setSelectedColumns(['amount', '2024', '2023', 'y'])
    table.setFilters([{ id: 1, column: '2024', filterType: FilterType.LessThan, parameter: '3' }])

    expect(table.getTrainingTable()).toEqual({
      columns: ['amount', '2024', '2023', 'y', 'site'],
      data: {
        amount: [null, 2],
        '2024': [1, 2],
        '2023': ['9007199254740992', '9007199254740993'],
        site: ['a', 'b'],
        y: ['9007199254740993', '9007199254740992'],
      },
    })
  })

  it('keeps mutable defaults separate on creation and after a reset', () => {
    const first = mountTable()
    const second = mountTable()
    const filter = { id: 1, column: 'feature', filterType: FilterType.Equals, parameter: '1' }

    first.selectedColumns.value.push('feature')
    first.getFilters.value.push(filter)
    first.columnTypes.value.feature = 'number'
    first.inputsOutputsColumns.value.push({ name: 'feature', variant: 'input' })

    expect(second.selectedColumns.value).toEqual([])
    expect(second.getFilters.value).toEqual([])
    expect(second.columnTypes.value).toEqual({})
    expect(second.inputsOutputsColumns.value).toEqual([])

    first.onRemoveFile()
    first.selectedColumns.value.push('other')
    first.getFilters.value.push(filter)
    first.columnTypes.value.other = 'string'
    const third = mountTable()

    for (const table of [second, third]) {
      expect(table.selectedColumns.value).toEqual([])
      expect(table.getFilters.value).toEqual([])
      expect(table.columnTypes.value).toEqual({})
      expect(table.inputsOutputsColumns.value).toEqual([])
    }
  })

  it('clears grouping on file removal and keeps subsequent resets empty', () => {
    const table = mountTable()
    table.changeGroup('old_column')
    table.onRemoveFile()
    expect(table.getGroup.value).toEqual([])

    table.changeGroup('new_column')
    table.onRemoveFile()
    expect(table.getGroup.value).toEqual([])
    expect(mountTable().getGroup.value).toEqual([])
  })

  it('clears grouping when switching files', async () => {
    const table = mountTable()
    table.changeGroup('old_column')
    const csv = 'feature,target\n1,2'
    await table.onSelectFile({ name: 'new.csv', size: csv.length, text: async () => csv } as File)
    await vi.waitFor(() => expect(table.isTableExist.value).toBe(true))

    expect(table.getGroup.value).toEqual([])
  })
})
