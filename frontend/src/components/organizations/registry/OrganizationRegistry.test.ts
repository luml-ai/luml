import { enableAutoUnmount, flushPromises, mount } from '@vue/test-utils'
import { createPinia, setActivePinia } from 'pinia'
import { afterEach, beforeEach, describe, expect, it, vi } from 'vitest'
import { BucketTypeEnum } from '@/lib/api/bucket-secrets/interfaces'
import OrganizationRegistry from './OrganizationRegistry.vue'
import AzureBucketForm from './AzureBucketForm.vue'
import S3BucketForm from './S3BucketForm.vue'

const mocks = vi.hoisted(() => ({ getBucketSecretsList: vi.fn(), toast: vi.fn() }))

vi.mock('@/lib/api', () => ({
  api: { bucketSecrets: { getBucketSecretsList: mocks.getBucketSecretsList } },
}))
vi.mock('@/stores/organization', () => ({
  useOrganizationStore: () => ({ currentOrganization: { id: 'org' } }),
}))
vi.mock('@luml/lui', async (importOriginal) => ({
  ...(await importOriginal<typeof import('@luml/lui')>()),
  useToast: () => ({ add: mocks.toast }),
}))

const bucket = {
  id: 'bucket-1',
  bucket_name: 'previous-bucket',
  endpoint: 'storage.example.com',
  created_at: '2026-11-01T00:00:00Z',
}

function mountRegistry() {
  return mount(OrganizationRegistry, {
    global: {
      stubs: { OrganizationBucketCreator: true, BucketSettings: true, UiPageLoader: true },
    },
  })
}

enableAutoUnmount(afterEach)

describe('organization buckets page', () => {
  beforeEach(() => {
    vi.resetAllMocks()
    setActivePinia(createPinia())
  })

  it('drops the rows and the count of the previous load when a reload fails', async () => {
    mocks.getBucketSecretsList.mockResolvedValueOnce([bucket])
    const loaded = mountRegistry()
    await flushPromises()
    expect(loaded.text()).toContain('previous-bucket')
    expect(loaded.text()).toContain('(1)')
    loaded.unmount()

    mocks.getBucketSecretsList.mockRejectedValueOnce(new Error('Buckets unavailable'))
    const failed = mountRegistry()
    await flushPromises()

    expect(failed.text()).toContain('Failed to load buckets.')
    expect(failed.text()).toContain('(0)')
    expect(failed.text()).not.toContain('previous-bucket')
    expect(failed.text()).not.toContain('No buckets created')
    expect(mocks.toast).toHaveBeenCalledExactlyOnceWith(
      expect.objectContaining({ severity: 'error', detail: 'Buckets unavailable' }),
    )
  })

  it('shows the rows again after a successful reload', async () => {
    mocks.getBucketSecretsList.mockRejectedValueOnce(new Error('Buckets unavailable'))
    const failed = mountRegistry()
    await flushPromises()
    failed.unmount()

    mocks.getBucketSecretsList.mockResolvedValueOnce([bucket])
    const reloaded = mountRegistry()
    await flushPromises()

    expect(reloaded.text()).toContain('previous-bucket')
    expect(reloaded.text()).not.toContain('Failed to load buckets.')
  })
})

describe('bucket forms', () => {
  it('requires the Azure container and connection string before emitting the form', async () => {
    const wrapper = mount(AzureBucketForm, { props: { loading: false } })
    await wrapper.get('form').trigger('submit')
    await vi.waitFor(() => expect(wrapper.text()).toContain('Please enter a valid container name'))
    expect(wrapper.text()).toContain('Please enter a valid connection string')
    expect(wrapper.emitted('submit')).toBeUndefined()

    await wrapper.get('#bucket_name').setValue('container')
    await wrapper.get('#endpoint').setValue('connection')
    await wrapper.get('form').trigger('submit')
    await vi.waitFor(() =>
      expect(wrapper.emitted('submit')).toEqual([
        [{ type: BucketTypeEnum.azure, bucket_name: 'container', endpoint: 'connection' }],
      ]),
    )
  })

  it('requires an S3 region and preserves the selected protocol on creation', async () => {
    const wrapper = mount(S3BucketForm, {
      props: { loading: false },
      global: { directives: { tooltip: {} } },
    })
    await wrapper.get('#bucket_name').setValue('storage')
    await wrapper.get('#endpoint').setValue('s3.example.com')
    await wrapper.get('#secure').trigger('click')
    await wrapper.get('form').trigger('submit')
    await vi.waitFor(() => expect(wrapper.get('#region').attributes('aria-invalid')).toBe('true'))
    expect(wrapper.emitted('submit')).toBeUndefined()

    await wrapper.get('#region').setValue('us-east-1')
    await wrapper.get('form').trigger('submit')
    await vi.waitFor(() =>
      expect(wrapper.emitted('submit')).toEqual([
        [
          {
            type: BucketTypeEnum.s3,
            bucket_name: 'storage',
            endpoint: 's3.example.com',
            region: 'us-east-1',
            secure: false,
            access_key: '',
            secret_key: '',
            session_token: '',
          },
        ],
      ]),
    )
  })

  it('retains existing S3 settings and omits blank credentials on update', async () => {
    const initialData = {
      type: BucketTypeEnum.s3,
      bucket_name: 'storage',
      endpoint: 's3.example.com',
      region: 'us-east-1',
      secure: false,
    } as const
    const wrapper = mount(S3BucketForm, {
      props: { initialData, loading: false, update: true },
      global: { directives: { tooltip: {} } },
    })
    await wrapper.get('#endpoint').setValue('')
    await wrapper.get('#secret_key').setValue(' ')
    await wrapper.get('#access_key').setValue('new-key')
    await wrapper.get('form').trigger('submit')
    await vi.waitFor(() =>
      expect(wrapper.emitted('submit')).toEqual([[{ ...initialData, access_key: 'new-key' }]]),
    )
  })
})
