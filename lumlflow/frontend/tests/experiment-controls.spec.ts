import { DOMWrapper, enableAutoUnmount, flushPromises, mount } from '@vue/test-utils'
import { createPinia } from 'pinia'
import { createMemoryHistory, createRouter } from 'vue-router'
import { afterEach, expect, it, vi } from 'vitest'
import ExperimentsGroupsTable from '@/components/experiments/groups/ExperimentsGroupsTable.vue'
import { useGroupsStore } from '@/store/groups'
import { ROUTE_NAMES } from '@/router/router.const'
import ExperimentSettings from '@/forms/ExperimentSettings.vue'
import ValuesCard from '@/table-cards/ValuesCard.vue'

vi.mock('@/api/api.service', () => ({
  apiService: {
    getGroups: async () => ({
      items: ['First', 'Second'].map((name) => ({
        id: name,
        name,
        description: null,
        tags: null,
        created_at: '2026-03-16T12:00:00Z',
        last_modified: null,
      })),
      cursor: null,
    }),
  },
}))

enableAutoUnmount(afterEach)
afterEach(() => {
  vi.restoreAllMocks()
})

it('keeps selection separate from opening a group and toggles server sorting', async () => {
  vi.spyOn(HTMLElement.prototype, 'clientHeight', 'get').mockReturnValue(200)
  const pinia = createPinia()
  const router = createRouter({
    history: createMemoryHistory(),
    routes: [
      { path: '/', component: ExperimentsGroupsTable },
      { path: '/groups/:groupId', name: ROUTE_NAMES.EXPERIMENT, component: { render: () => null } },
    ],
  })
  await router.push('/')
  const wrapper = mount(ExperimentsGroupsTable, { global: { plugins: [pinia, router] } })
  await flushPromises()
  const store = useGroupsStore(pinia)
  await wrapper.get('[aria-label="Select First"]').trigger('click')
  expect(store.selectedGroups.map((row) => row.name)).toEqual(['First'])
  await wrapper.get('[aria-label="Select all rows"]').trigger('click')
  expect(store.selectedGroups).toEqual(store.data)
  await wrapper.get('[aria-label="Select all rows"]').trigger('click')
  expect(store.selectedGroups).toEqual([])
  expect(router.currentRoute.value.path).toBe('/')
  const sort = wrapper
    .findAll('[role="columnheader"] button')
    .find((button) => button.text() === 'Last modified')!
  await sort.trigger('click')
  expect(store.queryParams).toMatchObject({ sort_by: 'last_modified', order: 'asc' })
  await sort.trigger('click')
  expect(store.queryParams.order).toBe('desc')
  await wrapper.get('[role="row"][tabindex]').trigger('click')
  await flushPromises()
  expect(router.currentRoute.value.path).toBe('/groups/First')
})

it.each(['group', 'experiment'] as const)(
  'shows schema errors and submits the edited %s fields',
  async (kind) => {
    const save = vi.fn().mockResolvedValue(undefined)
    mount(ExperimentSettings, {
      attachTo: document.body,
      props: { kind, save, record: { id: 'one', name: 'First', description: null, tags: ['old'] } },
    })
    await flushPromises()
    const body = new DOMWrapper(document.body)
    const name = body.get('input[name=name]')
    const submit = body.get('button[type=submit]')
    await name.setValue('ab')
    await submit.trigger('click')
    await vi.waitFor(() => expect(name.attributes('aria-invalid')).toBe('true'))
    expect(body.get('[role=alert]').attributes('id')).toBe(name.attributes('aria-describedby'))
    expect(body.get('[role=alert]').text()).toContain('3')
    expect(save).not.toHaveBeenCalled()
    await name.setValue('Changed')
    await body.get('input[name=description]').setValue('Updated description')
    await body.get('[aria-label="Remove old"]').trigger('click')
    await submit.trigger('click')
    await vi.waitFor(() =>
      expect(save).toHaveBeenCalledExactlyOnceWith('one', {
        name: 'Changed',
        description: 'Updated description',
        tags: [],
      }),
    )
  },
)

it('shows validation errors for individual tags under the tags input', async () => {
  const save = vi.fn()
  mount(ExperimentSettings, {
    attachTo: document.body,
    props: {
      kind: 'group',
      save,
      record: { id: 'one', name: 'Group', description: null, tags: ['valid', 'xy'] },
    },
  })
  await flushPromises()
  const body = new DOMWrapper(document.body)
  await body.get('button[type=submit]').trigger('click')
  const tags = body.get('[role=combobox]')
  await vi.waitFor(() => expect(tags.attributes('aria-invalid')).toBe('true'))
  expect(document.getElementById(tags.attributes('aria-describedby')!)?.textContent).toContain('3')
  expect(save).not.toHaveBeenCalled()
})

it('filters parameter names and preserves zero values', async () => {
  const card = mount(ValuesCard, {
    props: {
      label: 'Parameter',
      rows: [
        { name: 'alpha', value: 0 },
        { name: 'beta', value: 'blue' },
      ],
    },
  })
  await card.get('input').setValue('alpha')
  expect(card.get('tbody').text()).toBe('alpha0')
  await card.get('input').setValue('missing')
  expect(card.get('tbody').text()).toBe('No parameters found')
})

it('keeps loaded metric rows searchable outside the virtual viewport', async () => {
  vi.spyOn(HTMLElement.prototype, 'clientHeight', 'get').mockReturnValue(157)
  const card = mount(ValuesCard, {
    props: {
      label: 'Metric',
      rows: Array.from({ length: 60 }, (_, index) => ({ name: 'metric-' + index, value: index })),
    },
  })
  await flushPromises()
  expect(card.text()).toContain('metric-0')
  expect(card.text()).not.toContain('metric-59')
  await card.get('input').setValue('metric-59')
  expect(card.get('tbody').text()).toBe('metric-5959')
})
