import { flushPromises, mount } from '@vue/test-utils'
import { afterEach, beforeEach, describe, expect, it, vi } from 'vitest'
import { reactive } from 'vue'
import {
  DeploymentStatusEnum,
  MonitoringMode,
  type Deployment,
} from '@/lib/api/deployments/interfaces'
import DeploymentsTable from './DeploymentsTable.vue'

const { batchAction, confirmRequire, toastAdd } = vi.hoisted(() => ({
  batchAction: vi.fn(),
  confirmRequire: vi.fn(),
  toastAdd: vi.fn(),
}))
const orbitStore = reactive({
  getCurrentOrbitPermissions: { deployment: ['update', 'delete'] } as
    | { deployment: string[] }
    | undefined,
})

vi.mock('@/stores/orbits', () => ({ useOrbitsStore: () => orbitStore }))
vi.mock('@/stores/deployments', () => ({ useDeploymentsStore: () => ({ batchAction }) }))
vi.mock('@luml/lui', async (importOriginal) => ({
  ...(await importOriginal<typeof import('@luml/lui')>()),
  useConfirm: () => ({ require: confirmRequire }),
  useToast: () => ({ add: toastAdd }),
}))
const route = {
  query: {} as Record<string, string>,
  params: { organizationId: 'org-1', id: 'orbit-1' },
}
vi.mock('vue-router', () => ({
  useRoute: () => route,
  useRouter: () => ({ replace: vi.fn() }),
}))

function deployment(index: number, status = DeploymentStatusEnum.active): Deployment {
  return {
    id: `deployment-${index}`,
    name: `Deployment ${index}`,
    orbit_id: 'orbit-1',
    satellite_id: 'satellite-1',
    artifact_id: 'artifact-1',
    collection_id: 'collection-1',
    satellite_name: 'Satellite',
    artifact_name: 'Model',
    inference_url: '',
    status,
    monitoring_mode: MonitoringMode.off,
    secrets: {},
    tags: [],
    created_by_user: 'User',
    created_at: '',
    updated_at: '',
    description: '',
    dynamic_attributes_secrets: {},
    schemas: {},
    error_message: null,
  }
}

function mountTable(data = [deployment(1), deployment(2)]) {
  return mount(DeploymentsTable, {
    props: { data },
    global: {
      directives: { tooltip: () => undefined },
      stubs: {
        RouterLink: { template: '<a><slot /></a>' },
        DeploymentsEditor: true,
        DeploymentErrorModal: true,
        UiId: true,
        LuiDialog: {
          props: ['visible'],
          template:
            '<div v-if="visible"><slot name="header" /><slot /><slot name="footer" /></div>',
        },
        ForceDeleteConfirmDialog: {
          props: ['visible'],
          emits: ['confirm'],
          template:
            '<button v-if="visible" data-testid="force-confirm" @click="$emit(\'confirm\')">Confirm force delete</button>',
        },
      },
    },
  })
}

beforeEach(() => {
  route.query = {}
  orbitStore.getCurrentOrbitPermissions = { deployment: ['update', 'delete'] }
  batchAction.mockReset()
  confirmRequire.mockReset()
  toastAdd.mockReset()
  vi.stubGlobal(
    'matchMedia',
    vi.fn(() => ({ matches: false, addEventListener: vi.fn(), removeEventListener: vi.fn() })),
  )
})
afterEach(() => {
  vi.unstubAllGlobals()
})

function counter(wrapper: ReturnType<typeof mountTable>) {
  return wrapper.get('.counter').text()
}

describe('DeploymentsTable selection and batch actions', () => {
  it('selects individual rows and enables the toolbar actions only with a selection', async () => {
    const wrapper = mountTable()
    expect(counter(wrapper)).toBe('0 Selected')
    expect(wrapper.get('[data-testid="batch-stop"]').attributes('disabled')).toBeDefined()
    expect(wrapper.get('[data-testid="batch-delete"]').attributes('disabled')).toBeDefined()
    await wrapper.findAll('[role="checkbox"]')[1].trigger('click')
    expect(counter(wrapper)).toBe('1 Selected')
    expect(wrapper.get('[data-testid="batch-stop"]').attributes('disabled')).toBeUndefined()
    await wrapper.findAll('[role="checkbox"]')[2].trigger('click')
    expect(counter(wrapper)).toBe('2 Selected')
    await wrapper.findAll('[role="checkbox"]')[1].trigger('click')
    expect(counter(wrapper)).toBe('1 Selected')
  })

  it('renders every row without pagination and keeps the selection after a status refresh', async () => {
    const data = Array.from({ length: 12 }, (_, index) => deployment(index))
    const wrapper = mountTable(data)
    expect(wrapper.findAll('tbody tr')).toHaveLength(12)
    await wrapper.findAll('[role="checkbox"]')[0].trigger('click')
    expect(counter(wrapper)).toBe('12 Selected')
    await wrapper.setProps({
      data: data.map((row) => ({ ...row, status: DeploymentStatusEnum.not_responding })),
    })
    expect(counter(wrapper)).toBe('12 Selected')
    expect(
      wrapper
        .findAll('[role="checkbox"]')
        .slice(1)
        .every((input) => input.attributes('aria-checked') === 'true'),
    ).toBe(true)
  }, 15000)

  it('sorts by the displayed model and selects only matches when filtering', async () => {
    const wrapper = mountTable([
      { ...deployment(1), artifact_name: 'Zoo model' },
      { ...deployment(2), artifact_name: 'Another model' },
    ])
    await wrapper.get('th button.sort').trigger('click')
    expect(wrapper.get('tbody tr').text()).toContain('Another model')
    expect(wrapper.get('th[aria-sort]').attributes('aria-sort')).toBe('ascending')
    await wrapper.get('th button.sort').trigger('click')
    expect(wrapper.get('tbody tr').text()).toContain('Zoo model')
    const input = wrapper.get('input[placeholder="Search"]')
    await input.setValue('another')
    expect(wrapper.findAll('tbody tr')).toHaveLength(1)
    await wrapper.get('[aria-label="Select all deployments"]').trigger('click')
    await input.setValue('')
    expect(counter(wrapper)).toBe('1 Selected')
    expect(wrapper.get('[aria-label="Select Deployment 2"]').attributes('aria-checked')).toBe(
      'true',
    )
    await input.setValue('missing')
    expect(wrapper.get('tbody').text()).toBe('Deployments not found...')
  })

  it('stops the selection after confirmation and reports refusals', async () => {
    batchAction.mockResolvedValue({
      succeeded: ['deployment-1'],
      failed: [
        {
          deployment_id: 'deployment-2',
          name: 'Deployment 2',
          reason: 'already_pending',
          message: 'Deployment deletion already pending',
        },
      ],
    })
    const wrapper = mountTable()
    await wrapper.findAll('[role="checkbox"]')[0].trigger('click')
    await wrapper.get('[data-testid="batch-stop"]').trigger('click')
    expect(batchAction).not.toHaveBeenCalled()
    expect(confirmRequire).toHaveBeenCalledWith(
      expect.objectContaining({ header: 'Stop 2 deployments?' }),
    )
    confirmRequire.mock.calls[0][0].accept()
    await flushPromises()
    expect(batchAction).toHaveBeenCalledWith(
      'org-1',
      'orbit-1',
      ['deployment-1', 'deployment-2'],
      'undeploy',
    )
    expect(toastAdd).toHaveBeenCalledWith(
      expect.objectContaining({
        severity: 'success',
        detail: 'Deployment "Deployment 1" is stopping',
      }),
    )
    const results = wrapper.get('[data-testid="batch-results"]').text()
    expect(results).toContain('Deployment 2')
    expect(results).toContain('Deployment deletion already pending')
    expect(results).not.toContain('Deployment 1')
    expect(counter(wrapper)).toBe('1 Selected')
  })

  it('requires confirmation for force deletion and submits every selected row', async () => {
    batchAction.mockResolvedValue({ succeeded: ['deployment-1', 'deployment-2'], failed: [] })
    const wrapper = mountTable([
      deployment(1, DeploymentStatusEnum.failed),
      deployment(2, DeploymentStatusEnum.not_responding),
    ])
    await wrapper.findAll('[role="checkbox"]')[0].trigger('click')
    await wrapper.get('[data-testid="batch-delete"]').trigger('click')
    expect(batchAction).not.toHaveBeenCalled()
    await wrapper.get('[data-testid="force-confirm"]').trigger('click')
    await flushPromises()
    expect(batchAction).toHaveBeenCalledWith(
      'org-1',
      'orbit-1',
      ['deployment-1', 'deployment-2'],
      'delete',
    )
    expect(toastAdd).toHaveBeenCalledWith(
      expect.objectContaining({ severity: 'success', detail: '2 deployments deleted' }),
    )
    expect(wrapper.find('[data-testid="batch-results"]').exists()).toBe(false)
    expect(counter(wrapper)).toBe('0 Selected')
  })
})

it('hides deployment mutations from viewers even when the URL opens settings', async () => {
  route.query = { deployment: 'deployment-1' }
  orbitStore.getCurrentOrbitPermissions = { deployment: ['read'] }
  const wrapper = mountTable()
  expect(wrapper.find('[data-testid="batch-stop"]').exists()).toBe(false)
  expect(wrapper.find('[data-testid="batch-delete"]').exists()).toBe(false)
  expect(wrapper.find('[role="checkbox"]').exists()).toBe(false)
  expect(wrapper.find('[aria-label="Deployment settings"]').exists()).toBe(false)
  expect(wrapper.findComponent({ name: 'DeploymentsEditor' }).exists()).toBe(false)
  wrapper.unmount()
})

it('separates deployment editing from deletion and closes editing after access is revoked', async () => {
  orbitStore.getCurrentOrbitPermissions = { deployment: ['update'] }
  const wrapper = mountTable()
  expect(wrapper.find('[data-testid="batch-stop"]').exists()).toBe(false)
  await wrapper.findAll('[aria-label="Deployment settings"]')[0].trigger('click')
  expect(wrapper.getComponent({ name: 'DeploymentsEditor' }).props('deleteAvailable')).toBe(false)
  orbitStore.getCurrentOrbitPermissions = { deployment: ['update', 'delete'] }
  await flushPromises()
  expect(wrapper.getComponent({ name: 'DeploymentsEditor' }).props('deleteAvailable')).toBe(true)
  expect(wrapper.find('[data-testid="batch-stop"]').exists()).toBe(true)
  orbitStore.getCurrentOrbitPermissions = { deployment: ['read'] }
  await flushPromises()
  expect(wrapper.findComponent({ name: 'DeploymentsEditor' }).exists()).toBe(false)
  wrapper.unmount()
})

it('checks delete permission again before accepting a pending stop confirmation', async () => {
  const wrapper = mountTable()
  await wrapper.findAll('[role="checkbox"]')[1].trigger('click')
  await wrapper.get('[data-testid="batch-stop"]').trigger('click')
  orbitStore.getCurrentOrbitPermissions = { deployment: ['update'] }
  confirmRequire.mock.calls[0][0].accept()
  await flushPromises()
  expect(batchAction).not.toHaveBeenCalled()
  wrapper.unmount()
})

it('opens settings from the URL once deployment permissions arrive', async () => {
  route.query = { deployment: 'deployment-2' }
  orbitStore.getCurrentOrbitPermissions = undefined
  const wrapper = mountTable()
  expect(wrapper.findComponent({ name: 'DeploymentsEditor' }).exists()).toBe(false)
  orbitStore.getCurrentOrbitPermissions = { deployment: ['read', 'update'] }
  await flushPromises()
  expect(wrapper.getComponent({ name: 'DeploymentsEditor' }).props('data')).toMatchObject({
    id: 'deployment-2',
  })
  wrapper.unmount()
})
