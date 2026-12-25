import { flushPromises, mount } from '@vue/test-utils'
import { expect, it, vi } from 'vitest'
import PrimeVue from 'primevue/config'
import Button from 'primevue/button'
import ToastService from 'primevue/toastservice'
import FileInput from '@/components/ui/FileInput.vue'
import TabularDashboard from '@/components/runtime/dashboard/tabular/index.vue'
import RuntimePage from './RuntimePage.vue'

const { fromBuffer, requireConfirm, setGuard } = vi.hoisted(() => ({
  fromBuffer: vi.fn(),
  requireConfirm: vi.fn(),
  setGuard: vi.fn(),
}))

vi.mock('@fnnx-ai/web', () => ({ Model: { fromBuffer } }))
vi.mock('primevue/useconfirm', () => ({ useConfirm: () => ({ require: requireConfirm }) }))
vi.mock('@/hooks/useRouteLeaveConfirm', () => ({ useRouteLeaveConfirm: () => ({ setGuard }) }))

it('allows a tabular upload after an unsupported model and confirms exit only on the dashboard', async () => {
  const wrapper = mount(RuntimePage, {
    global: {
      plugins: [PrimeVue, ToastService],
      components: { DButton: Button },
      stubs: { FileInput: true, TabularDashboard: true },
    },
  })
  const file = Object.assign(new File(['model'], 'model.luml'), {
    arrayBuffer: async () => new ArrayBuffer(1),
  })
  fromBuffer.mockResolvedValueOnce({
    getManifest: () => ({
      variant: 'pyfunc',
      producer_tags: ['dataforce.studio::prompt_optimization:v1'],
    }),
  })
  wrapper.getComponent(FileInput).vm.$emit('select-file', file)
  await flushPromises()
  expect(wrapper.get('[role="status"]').text()).toContain('not supported in the browser')
  expect(wrapper.get('.navigation button').attributes('disabled')).toBeDefined()
  expect(wrapper.findComponent(TabularDashboard).exists()).toBe(false)
  expect(setGuard.mock.lastCall?.[0]).toBe(false)

  const tag = 'dataforce.studio::tabular_classification:v1'
  const model = {
    getManifest: () => ({ variant: 'pipeline', producer_tags: [tag] }),
    warmup: vi.fn(),
  }
  fromBuffer.mockResolvedValueOnce(model)
  wrapper.getComponent(FileInput).vm.$emit('select-file', file)
  await flushPromises()
  expect(wrapper.find('[role="status"]').exists()).toBe(false)
  await wrapper.get('.navigation button').trigger('click')
  const dashboard = wrapper.getComponent(TabularDashboard)
  expect(dashboard.props()).toMatchObject({ model, currentTag: tag })
  expect(setGuard.mock.lastCall?.[0]).toBe(true)
  dashboard.vm.$emit('finish')
  await flushPromises()
  expect(wrapper.findComponent(TabularDashboard).exists()).toBe(true)
  requireConfirm.mock.calls[0][0].accept()
  await flushPromises()
  expect(wrapper.getComponent(FileInput).props('file')).toEqual({})
  expect(setGuard.mock.lastCall?.[0]).toBe(false)
  wrapper.unmount()
})
