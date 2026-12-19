import { mount } from '@vue/test-utils'
import { afterEach, beforeEach, describe, expect, it, vi } from 'vitest'
import { nextTick } from 'vue'
import DeploymentsCreateModal from './DeploymentsCreateModal.vue'
import { getInitialFormData } from '../deployments.const'
import type { CreateDeploymentForm } from '../deployments.interfaces'
import type { CreateDeploymentPayload } from '@/lib/api/deployments/interfaces'

beforeEach(() => {
  vi.useFakeTimers({ toFake: ['setTimeout', 'clearTimeout'] })
})
afterEach(() => {
  vi.useRealTimers()
})

const push = vi.fn()
const addToast = vi.fn()
vi.mock('vue-router', () => ({ useRouter: () => ({ push }) }))

const deploymentsStore = {
  deployments: [],
  createDeployment: vi.fn(),
}

vi.mock('@/stores/collections', () => ({
  useCollectionsStore: () => ({
    requestInfo: { organizationId: 'org-1', orbitId: 'orbit-1' },
  }),
}))

vi.mock('@/stores/deployments', () => ({
  useDeploymentsStore: () => deploymentsStore,
}))

vi.mock('@luml/lui', async (importOriginal) => {
  const actual = (await importOriginal()) as Record<string, unknown>
  return { ...actual, useToast: () => ({ add: addToast }) }
})

const modelSettingsStub = {
  name: 'DeploymentsFormModelSettings',
  props: ['modelId'],
  emits: ['update:modelId', 'modelChanged'],
  template: '<div />',
}

const satelliteSettingsStub = {
  name: 'DeploymentsFormSatelliteSettings',
  props: ['fields', 'satelliteId'],
  emits: ['update:fields', 'update:satelliteId'],
  template: '<button data-testid="seed-fields" @click="$emit(\'update:fields\', seededFields)" />',
  data: () => ({ seededFields: [] }),
}

function mountModal() {
  return mount(DeploymentsCreateModal, {
    props: { visible: true, initialCollectionId: 'collection-1' },
    global: {
      stubs: {
        LuiDialog: { template: '<div><slot name="header" /><slot /></div>' },
        LuiButton: { props: ['label'], template: '<button>{{ label }}</button>' },
        DeploymentsFormModelSettings: modelSettingsStub,
        DeploymentsFormSatelliteSettings: satelliteSettingsStub,
      },
    },
  })
}

async function submitWithFields(fields: Record<string, unknown>[]) {
  const wrapper = mountModal()
  await wrapper.get('input[name="name"]').setValue('My deployment')
  const modelSettings = wrapper.getComponent(modelSettingsStub)
  modelSettings.vm.$emit('update:modelId', 'model-1')
  await nextTick()
  modelSettings.vm.$emit('modelChanged', { id: 'model-1' })
  const settings = wrapper.getComponent(satelliteSettingsStub)
  settings.vm.$emit('update:satelliteId', 'satellite-1')
  settings.vm.seededFields = fields.map((field) => ({ validators: [], required: false, ...field }))
  await settings.get('[data-testid="seed-fields"]').trigger('click')
  await wrapper.get('form').trigger('submit')
  await vi.runAllTimersAsync()
}

describe('DeploymentsCreateModal satellite parameters', () => {
  beforeEach(() => {
    deploymentsStore.createDeployment.mockReset()
    deploymentsStore.createDeployment.mockResolvedValue(undefined)
  })

  it('submits untouched defaults as flat scalar parameters', async () => {
    await submitWithFields([
      { key: 'replicas', value: 1 },
      { key: 'memory', value: '2Gi' },
      { key: 'use_gpu', value: false },
    ])

    expect(deploymentsStore.createDeployment).toHaveBeenCalledWith(
      'org-1',
      'orbit-1',
      expect.objectContaining({
        satellite_parameters: { replicas: 1, memory: '2Gi', use_gpu: false },
      }),
    )
  })

  it('rejects invalid parameters declared by the selected satellite', async () => {
    await submitWithFields([
      { key: 'replicas', value: 0, required: true, validators: [{ type: 'min', value: 1 }] },
    ])
    expect(deploymentsStore.createDeployment).not.toHaveBeenCalled()
  })

  it('offers navigation to the deployment list after a successful creation', async () => {
    await submitWithFields([])
    const { action, detail } = addToast.mock.calls[0][0]
    expect(detail).toBe('Deployment My deployment was successfully created.')
    expect(action.label).toBe('Go to Deployments')
    action.onClick()
    expect(push).toHaveBeenCalledWith({ name: 'orbit-deployments' })
  })

  it('omits an untouched field from an old declaration without a default', async () => {
    await submitWithFields([{ key: 'legacy_setting', value: null }])

    expect(deploymentsStore.createDeployment).toHaveBeenCalledWith(
      'org-1',
      'orbit-1',
      expect.objectContaining({ satellite_parameters: {} }),
    )
  })
})

function mountModalWithModelSettings() {
  return mount(DeploymentsCreateModal, {
    props: { visible: true, initialCollectionId: 'collection-1' },
    global: {
      stubs: {
        LuiDialog: { template: '<div><slot name="header" /><slot /></div>' },
        LuiButton: {
          props: ['label', 'disabled'],
          template: '<button :disabled="disabled">{{ label }}</button>',
        },
        DeploymentsFormModelSettings: {
          name: 'DeploymentsFormModelSettings',
          props: ['modelId'],
          template: '<div />',
        },
        DeploymentsFormSatelliteSettings: {
          name: 'DeploymentsFormSatelliteSettings',
          props: ['satelliteId', 'fields', 'monitoringEnabled', 'selectedModel'],
          template: '<div />',
        },
      },
    },
  })
}

describe('DeploymentsCreateModal', () => {
  it('clears the satellite and disables Deploy when the model changes', async () => {
    const wrapper = mountModalWithModelSettings()
    await wrapper.get('input[name="name"]').setValue('New deployment')
    const modelSettings = wrapper.getComponent({ name: 'DeploymentsFormModelSettings' })
    const satelliteSettings = wrapper.getComponent({ name: 'DeploymentsFormSatelliteSettings' })
    const deployButton = () => wrapper.get('button[type="submit"]')

    modelSettings.vm.$emit('update:modelId', 'model-a')
    await nextTick()
    modelSettings.vm.$emit('model-changed', { id: 'model-a' })
    satelliteSettings.vm.$emit('update:satelliteId', 'satellite-a')
    satelliteSettings.vm.$emit('update:fields', [
      { key: 'field', value: 'old-value', validators: [], required: false },
    ])
    satelliteSettings.vm.$emit('update:monitoringEnabled', true)
    await vi.runAllTimersAsync()

    expect(satelliteSettings.props('satelliteId')).toBe('satellite-a')
    expect(deployButton().attributes('disabled')).toBeUndefined()

    modelSettings.vm.$emit('update:modelId', 'model-b')
    await nextTick()

    expect(satelliteSettings.props('satelliteId')).toBe('')
    expect(satelliteSettings.props('fields')).toEqual([])
    expect(satelliteSettings.props('monitoringEnabled')).toBe(false)
    expect(satelliteSettings.props('selectedModel')).toBeNull()
    expect(deployButton().attributes('disabled')).toBeDefined()

    wrapper.unmount()
  })
})

describe('DeploymentsCreateModal getPayload', () => {
  function getPayload(form: CreateDeploymentForm) {
    const wrapper = mountModal()
    const payload = (
      wrapper.vm as unknown as {
        getPayload: (form: CreateDeploymentForm) => CreateDeploymentPayload
      }
    ).getPayload(form)
    wrapper.unmount()
    return payload
  }

  it('includes custom variables alongside manifest variables', () => {
    const form = getInitialFormData()
    form.notSecretEnvs = [{ key: 'FROM_MANIFEST', value: '1', label: 'Manifest variable' }]
    form.customVariables = [{ key: 'LOG_LEVEL', value: 'debug' }]

    expect(getPayload(form).env_variables).toEqual({ FROM_MANIFEST: '1', LOG_LEVEL: 'debug' })
  })

  it('omits incomplete custom rows and unset manifest variables', () => {
    const form = getInitialFormData()
    form.notSecretEnvs = [{ key: 'UNSET', value: null, label: 'Unset variable' }]
    form.customVariables = [
      { key: '', value: '' },
      { key: '', value: 'orphan' },
      { key: 'EMPTY', value: '' },
      { key: 'NULL', value: null },
      { key: 'ZERO', value: '0' },
    ]

    expect(getPayload(form).env_variables).toEqual({ ZERO: '0' })
  })

  it('uses custom values when a key also appears in the manifest', () => {
    const form = getInitialFormData()
    form.notSecretEnvs = [{ key: 'LOG_LEVEL', value: 'info', label: 'Log level' }]
    form.customVariables = [{ key: 'LOG_LEVEL', value: 'debug' }]

    expect(getPayload(form).env_variables).toEqual({ LOG_LEVEL: 'debug' })
  })

  it('keeps manifest variables when there are no custom variables', () => {
    const form = getInitialFormData()
    form.notSecretEnvs = [{ key: 'FROM_MANIFEST', value: '1', label: 'Manifest variable' }]

    expect(getPayload(form).env_variables).toEqual({ FROM_MANIFEST: '1' })
  })
})
