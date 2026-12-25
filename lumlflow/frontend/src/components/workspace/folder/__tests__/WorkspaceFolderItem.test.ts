import { mount } from '@vue/test-utils'
import { createPinia, setActivePinia } from 'pinia'
import PrimeVue from 'primevue/config'
import { beforeEach, describe, expect, it } from 'vitest'
import { createMemoryHistory, createRouter } from 'vue-router'
import type { IWorkspaceFolderItem } from '../interface'
import WorkspaceFolderItem from '../WorkspaceFolderItem.vue'

const file: IWorkspaceFolderItem = {
  id: '/store/run/models/net.luml',
  name: 'net.luml',
  type: 'file',
  path: '/store/run/models/net.luml',
  size: 10,
}

function row(item: IWorkspaceFolderItem) {
  const router = createRouter({
    history: createMemoryHistory(),
    routes: [{ path: '/:all(.*)', component: { template: '<div />' } }],
  })
  return mount(WorkspaceFolderItem, {
    props: { item, selected: false, busy: false },
    global: { plugins: [PrimeVue, router] },
  })
}

describe('WorkspaceFolderItem', () => {
  beforeEach(() => setActivePinia(createPinia()))

  it('offers the actions menu for an ordinary file', () => {
    const wrapper = row(file)
    expect(wrapper.find('[aria-label="Actions for net.luml"]').exists()).toBe(true)
    expect(wrapper.find('.read-only').exists()).toBe(false)
  })

  it('offers no actions for a file of the experiment store and says why', () => {
    const wrapper = row({ ...file, read_only: true })
    expect(wrapper.find('[aria-label="Actions for net.luml"]').exists()).toBe(false)
    expect(wrapper.get('.read-only').attributes('title')).toBe(
      'Read-only. The experiment store lives here.',
    )
  })
})
