import { mount, shallowMount } from '@vue/test-utils'
import { afterEach, beforeEach, describe, expect, it, vi } from 'vitest'
import DeploymentsFormModelSettings from './DeploymentsFormModelSettings.vue'
import ModelCollectionSelect from './ModelCollectionSelect.vue'
import { defineComponent, ref } from 'vue'
import { useForm } from 'vee-validate'
import { getInitialFormData } from '../../deployments.const'
import { createDeploymentResolver } from '@/utils/forms/resolvers'

beforeEach(() => {
  vi.useFakeTimers({ toFake: ['setTimeout', 'clearTimeout'] })
})
afterEach(() => {
  vi.useRealTimers()
})

const harness = vi.hoisted(() => ({
  getArtifact: vi.fn(),
}))

vi.mock('@/stores/artifacts', () => ({
  useArtifactsStore: () => ({ getArtifact: harness.getArtifact }),
}))
vi.mock('@/stores/collections', () => ({
  useCollectionsStore: () => ({ requestInfo: { organizationId: 'org-1', orbitId: 'orbit-1' } }),
}))
vi.mock('@/stores/orbit-secrets', () => ({
  useSecretsStore: () => ({ loadSecrets: vi.fn().mockResolvedValue(undefined), secretsList: [] }),
}))
vi.mock('@/lib/fnnx/FnnxService', () => ({
  FnnxService: {
    getDynamicAttributes: (manifest: { attribute: string }) => ({
      secrets: [],
      notSecrets: [{ name: manifest.attribute }],
    }),
    getEnvVars: () => ({ secrets: [], notSecrets: [] }),
  },
}))
vi.mock('vue-router', () => ({
  useRoute: () => ({ params: { organizationId: 'org-1', id: 'orbit-1' } }),
}))
vi.mock('@luml/lui', async (importOriginal) => {
  const actual = (await importOriginal()) as Record<string, unknown>
  return { ...actual, useToast: () => ({ add: vi.fn() }) }
})

function deferred<T>() {
  let resolve!: (value: T) => void
  const promise = new Promise<T>((res) => {
    resolve = res
  })
  return { promise, resolve }
}

function model(id: string) {
  return { id, manifest: { attribute: `${id}-attribute` } }
}

describe('DeploymentsFormModelSettings', () => {
  it('passes deployment collection settings through the model collection selector', async () => {
    const wrapper = shallowMount(DeploymentsFormModelSettings, {
      props: { collectionId: 'collection-1', initialCollectionId: 'collection-1' },
      global: { mocks: { $route: { params: { organizationId: 'org-1', id: 'orbit-1' } } } },
    })
    await vi.runAllTimersAsync()

    const select = wrapper.getComponent(ModelCollectionSelect)
    expect(select.props()).toMatchObject({
      modelValue: 'collection-1',
      initialCollectionId: 'collection-1',
      disabled: true,
      organizationId: 'org-1',
      orbitId: 'orbit-1',
    })
    select.vm.$emit('update:modelValue', 'collection-2')
    expect(wrapper.emitted('update:collectionId')).toEqual([['collection-2']])
    wrapper.unmount()
  })

  it('keeps the latest model when an earlier model request resolves last', async () => {
    const requestA = deferred<ReturnType<typeof model>>()
    const requestB = deferred<ReturnType<typeof model>>()
    harness.getArtifact.mockImplementation((id: string) =>
      id === 'model-a' ? requestA.promise : requestB.promise,
    )
    const wrapper = shallowMount(DeploymentsFormModelSettings, {
      props: { collectionId: 'collection-1', modelId: 'model-a' },
      global: { mocks: { $route: { params: { organizationId: 'org-1', id: 'orbit-1' } } } },
    })
    await vi.runAllTimersAsync()

    await wrapper.setProps({ modelId: 'model-b' })
    requestB.resolve(model('model-b'))
    await vi.runAllTimersAsync()
    requestA.resolve(model('model-a'))
    await vi.runAllTimersAsync()

    expect(harness.getArtifact).toHaveBeenCalledTimes(2)
    const changedModels = wrapper.emitted('modelChanged')?.map(([emitted]) => emitted)
    expect(changedModels?.at(-1)).toEqual(model('model-b'))
    expect(changedModels).not.toContainEqual(model('model-a'))
    expect(wrapper.emitted('update:dynamicAttributes')?.at(-1)).toEqual([
      [{ key: 'model-b-attribute', label: 'model-b-attribute', value: null }],
    ])
  })
})

describe('DeploymentsFormModelSettings custom variable validation', () => {
  it('shows errors for an empty row on blur and clears them after correction', async () => {
    const wrapper = mount(
      defineComponent({
        components: { DeploymentsFormModelSettings },
        setup() {
          const values = ref({
            ...getInitialFormData(),
            name: 'Deployment',
            collectionId: 'collection-1',
            modelId: 'model-1',
            satelliteId: 'satellite-1',
          })
          const { defineField, meta } = useForm<typeof values.value>({
            initialValues: values.value,
            validationSchema: createDeploymentResolver(values),
          })
          const [customVariables] = defineField('customVariables')
          return { customVariables, meta }
        },
        template: `
          <DeploymentsFormModelSettings v-model:custom-variables="customVariables" />
        `,
      }),
      {
        global: {
          mocks: { $route: { params: { organizationId: 'org-1', id: 'orbit-1' } } },
          stubs: { ModelCollectionSelect: true, ModelSelect: true, SecretsSelect: true },
        },
      },
    )
    await vi.runAllTimersAsync()
    await wrapper.get('button').trigger('click')
    await vi.runAllTimersAsync()
    await wrapper.get('input[placeholder="Enter key"]').trigger('blur')
    await vi.runAllTimersAsync()
    await wrapper.get('input[placeholder="Enter value"]').trigger('blur')
    await vi.runAllTimersAsync()

    const row = wrapper.get('.custom-variables__item')
    expect(row.findAll('[role="alert"]').map((message) => message.text())).toEqual([
      'Key is required',
      'Value is required',
    ])
    expect(row.get('input[placeholder="Enter key"]').attributes('aria-invalid')).toBe('true')
    expect(row.get('input[placeholder="Enter value"]').attributes('aria-invalid')).toBe('true')

    await row.get('input[placeholder="Enter key"]').setValue('LOG_LEVEL')
    await vi.runAllTimersAsync()
    expect(row.findAll('[role="alert"]').map((message) => message.text())).toEqual([
      'Value is required',
    ])

    await row.get('input[placeholder="Enter value"]').setValue('debug')
    await vi.runAllTimersAsync()

    expect(row.findAll('[role="alert"]')).toHaveLength(0)
    expect(wrapper.vm.meta.valid).toBe(true)
    wrapper.unmount()
  })
})
