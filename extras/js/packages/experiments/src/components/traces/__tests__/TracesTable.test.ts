import { LuiServices } from '@luml/lui'
import { enableAutoUnmount, flushPromises, mount } from '@vue/test-utils'
import { createPinia } from 'pinia'
import { afterEach, expect, it, vi } from 'vitest'
import { stubVirtualViewport } from '../../../../../../tests/virtualViewport'
import { useAnnotationsStore } from '@/store/annotations'
import TracesTable from '../TracesTable.vue'

enableAutoUnmount(afterEach)
afterEach(() => {
  vi.restoreAllMocks()
  vi.unstubAllGlobals()
})

it('sorts traces on the server and keeps feedback summaries and eval links with their columns', async () => {
  stubVirtualViewport()
  const pinia = createPinia()
  const row = {
    trace_id: 'trace-1',
    execution_time: 3000,
    'quality (feedback)': { positiveCount: 3, negativeCount: 1 },
    evals: ['eval-1', 'eval-2'],
    created_at: '2025-01-01',
  }
  const view = mount(TracesTable, {
    global: { plugins: [LuiServices, pinia] },
    props: { artifactId: 'model', data: [row], selectedColumns: Object.keys(row) },
  })
  useAnnotationsStore(pinia).tracesAnnotationsSummary = {
    feedback: [{ name: 'quality', total: 4, counts: { true: 3, false: 1 } }],
    expectations: [],
  }
  await flushPromises()
  expect(view.get('th[aria-sort="descending"]').text()).toContain('creation time')
  await view.get('th[aria-label="execution time"] button').trigger('click')
  expect(view.emitted('sort')).toEqual([[{ sortField: 'execution_time', sortOrder: 'asc' }]])
  expect(view.findAll('td button').map((button) => button.text())).toEqual(['trace-1', 'eval-1'])
  expect(view.text()).toContain('+1')
  expect(view.text()).not.toContain('75%')
  await view.get('button[aria-expanded="false"]').trigger('click')
  expect(view.text()).toContain('75%')
  expect(view.text()).toContain('25%')
  await view.setProps({ selectedColumns: ['trace_id'] })
  expect(view.text()).not.toContain('feedback')
  expect(view.text()).not.toContain('eval-1')
  await view.setProps({ data: [] })
  expect(view.text()).toContain('No traces found...')
})
