import { enableAutoUnmount, flushPromises, mount } from '@vue/test-utils'
import { afterEach, beforeEach, describe, expect, it, vi } from 'vitest'
import { stubVirtualViewport } from '../../../../../tests/virtualViewport'
import FileTree from '../FileTree.vue'
import type { FileNode } from '../../interfaces/interfaces'

enableAutoUnmount(afterEach)
beforeEach(stubVirtualViewport)
afterEach(() => {
  vi.restoreAllMocks()
  vi.unstubAllGlobals()
})

const report: FileNode = { name: 'report.txt', path: 'attachments/docs/report.txt', type: 'file' }
const notes: FileNode = { name: 'notes.txt', path: 'attachments/notes.txt', type: 'file' }
const tree: FileNode[] = [
  { name: 'docs', type: 'folder', children: [report] },
  { name: 'images', type: 'folder', children: [] },
  notes,
]

async function selectedNames(selected: FileNode | null): Promise<string[]> {
  const wrapper = mount(FileTree, { props: { tree, selected } })
  await flushPromises()
  expect(wrapper.findAll('[role="treeitem"]')).toHaveLength(3)
  return wrapper.findAll('[aria-selected="true"]').map((row) => row.text())
}

describe('FileTree selection', () => {
  it('marks no row as selected when nothing is selected', async () => {
    expect(await selectedNames(null)).toEqual([])
  })

  it('marks only the selected file', async () => {
    expect(await selectedNames(notes)).toEqual(['notes.txt'])
  })

  it('never matches path-less folders to a selected node without a path', async () => {
    expect(await selectedNames({ name: 'orphan.txt', type: 'file' })).toEqual([])
  })

  it('expands folders independently and emits the full file on selection', async () => {
    const wrapper = mount(FileTree, { props: { tree, selected: notes } })
    await flushPromises()
    const folders = wrapper.findAll('[aria-expanded]')
    await folders[1]!.trigger('click')
    await folders[0]!.trigger('click')
    expect(wrapper.emitted('select')).toBeUndefined()
    expect(wrapper.get('[aria-selected="true"]').text()).toBe('notes.txt')
    await wrapper.get('[aria-level="2"]').trigger('keydown', { key: 'Enter' })
    await flushPromises()
    expect(wrapper.emitted('select')).toEqual([[report]])
  })
})
