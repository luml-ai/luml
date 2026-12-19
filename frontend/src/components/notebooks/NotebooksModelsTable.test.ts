import type { LumlFile } from '@/lib/databases/database.interfaces'
import { mount } from '@vue/test-utils'
import { describe, expect, it } from 'vitest'
import NotebooksModelsTable from './NotebooksModelsTable.vue'

describe('NotebooksModelsTable model sizes', () => {
  it('displays bytes, kilobytes, and correct megabytes at and above the boundary', () => {
    const wrapper = mount(NotebooksModelsTable, {
      props: {
        files: [999, 1000, 1000000, 12345678].map<LumlFile>((size) => ({
          name: 'model',
          path: String(size),
          content: null,
          format: 'json',
          last_modified: new Date(0),
          mimetype: '',
          type: '"notebook"',
          writable: false,
          size,
          created: new Date(0),
        })),
      },
      global: { stubs: { NotebooksModelAction: true } },
    })

    expect(wrapper.findAll('.model-size').map((cell) => cell.text())).toEqual([
      '999.00 B',
      '1.00 KB',
      '1.00 MB',
      '12.35 MB',
    ])
  })
})
