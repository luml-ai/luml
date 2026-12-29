import { LuiServices } from '@luml/lui'
import { flushPromises, mount } from '@vue/test-utils'
import { createPinia } from 'pinia'
import { expect, it, vi } from 'vitest'
import { useArtifactLinksStore } from '@/stores/artifact-links/artifact-links'
import LinksTable from './LinksTable.vue'

const listEntries = vi.hoisted(() => vi.fn())
vi.mock('@/lib/api', () => ({ api: { orbitTracks: { listEntries } } }))
vi.mock('vue-router', () => ({
  useRoute: () => ({ params: { organizationId: 'org', id: 'orbit', trackId: 'track' } }),
}))

it('selects loaded links and clears selection when server sorting restarts paging', async () => {
  listEntries
    .mockResolvedValueOnce({ items: [{ id: 'first', artifact_name: 'Model' }], cursor: 'next' })
    .mockResolvedValueOnce({ items: [{ id: 'second', artifact_name: 'Other' }], cursor: null })
    .mockResolvedValue({ items: [], cursor: null })
  const pinia = createPinia()
  const wrapper = mount(LinksTable, {
    global: {
      plugins: [pinia, LuiServices],
      directives: { tooltip: {} },
      stubs: {
        RouterLink: true,
        LuiVirtualList: {
          name: 'LuiVirtualList',
          props: ['items'],
          template:
            '<div><slot v-for="item in items" name="item" :item="item" /><slot v-if="!items.length" name="empty" /></div>',
        },
      },
    },
  })
  const links = useArtifactLinksStore(pinia)
  await flushPromises()
  await wrapper.get('[aria-label="Select Model"]').trigger('click')
  expect(links.selectedEntries.map((entry) => entry.id)).toEqual(['first'])
  wrapper.getComponent({ name: 'LuiVirtualList' }).vm.$emit('lazy-load', { first: 0, last: 1 })
  await flushPromises()
  expect(listEntries).toHaveBeenLastCalledWith(
    'org',
    'orbit',
    'track',
    expect.objectContaining({ cursor: 'next' }),
  )
  await wrapper.get('[aria-label="Select all loaded links"]').trigger('click')
  expect(links.selectedEntries.map((entry) => entry.id)).toEqual(['first', 'second'])
  const sort = wrapper.get('.sort')
  for (const order of ['asc', 'desc']) {
    await sort.trigger('click')
    await flushPromises()
    expect(listEntries).toHaveBeenLastCalledWith(
      'org',
      'orbit',
      'track',
      expect.objectContaining({ cursor: null, sort_by: 'artifact_name', order }),
    )
    expect(links.selectedEntries).toEqual([])
    expect(wrapper.text()).toContain('No links to show')
  }
  wrapper.unmount()
})
