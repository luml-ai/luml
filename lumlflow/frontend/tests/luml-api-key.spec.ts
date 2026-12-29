import { afterEach, beforeEach, describe, expect, it, vi } from 'vitest'
import { DOMWrapper, flushPromises, mount } from '@vue/test-utils'
import { createPinia, setActivePinia } from 'pinia'
import { AxiosError, type AxiosAdapter, type InternalAxiosRequestConfig } from 'axios'
import { ref, type Ref } from 'vue'

const service = vi.hoisted(() => ({
  checkAuth: vi.fn(),
  getLumlOrganizations: vi.fn(),
  getLumlOrbits: vi.fn(),
  getLumlCollections: vi.fn(),
  getExperimentModels: vi.fn(),
  uploadArtifact: vi.fn(),
  previewUpload: vi.fn(),
}))
const toast = vi.hoisted(() => ({ add: vi.fn() }))
const upload = vi.hoisted(() => ({
  follow: vi.fn(),
  error: null as unknown as Ref<string | null>,
  errorCode: null as unknown as Ref<string | null>,
}))

vi.mock('@/api/api.service', async () => {
  const { api } = await import('@/api/client')
  return {
    apiService: {
      ...service,
      // The real request, so the client's 401 handling is part of what is tested.
      setApiKey: async (apiKey: string) =>
        (await api.post('/auth/api-key', { api_key: apiKey })).data,
    },
  }
})
vi.mock('@luml/lui', async (importOriginal) => ({
  ...(await importOriginal<typeof import('@luml/lui')>()),
  useToast: () => toast,
}))
vi.mock('@/hooks/useUpload', () => ({
  useUpload: () => ({
    progress: ref(null),
    loading: ref(false),
    error: upload.error,
    errorCode: upload.errorCode,
    complete: ref(false),
    uploaded: ref([]),
    upload: vi.fn(),
    follow: upload.follow,
  }),
  describeUploaded: () => 'Uploaded to LUML',
}))

import { api } from '@/api/client'
import { sessionTokenRejected } from '@/api/session'
import { LUML_API_KEY_INVALID, LUML_API_KEY_MISSING } from '@/helpers/errors'
import { isApiKeyDismissed, useAuthStore } from '@/store/auth'
import ApiKeyModal from '@/components/api-key/ApiKeyModal.vue'
import UploadButton from '@/components/upload/UploadButton.vue'
import UploadModal from '@/components/upload/UploadModal.vue'
import CollectionField from '@/components/upload/CollectionField.vue'
import { LuiSelect } from '@luml/lui'
import { settle } from './fakes'

function failure(status: number, detail: unknown) {
  const config = { headers: {} } as InternalAxiosRequestConfig
  return new AxiosError('failed', String(status), config, null, {
    data: { detail },
    status,
    statusText: '',
    headers: {},
    config,
  })
}

const keyRejected = () =>
  failure(422, { code: LUML_API_KEY_INVALID, message: 'LUML API key is not valid' })
const keyMissing = () =>
  failure(422, { code: LUML_API_KEY_MISSING, message: 'LUML API key is not set' })

/** Answers `/auth/api-key` through the real client: `ok` saves the key, otherwise `status`. */
function answerApiKey(status: number, detail?: unknown) {
  const adapter: AxiosAdapter = async (config) => {
    if (status < 400) return { data: null, status, statusText: 'OK', headers: {}, config }
    throw new AxiosError('failed', String(status), config, null, {
      data: { detail },
      status,
      statusText: '',
      headers: {},
      config,
    })
  }
  api.defaults.adapter = adapter
}

beforeEach(() => {
  setActivePinia(createPinia())
  vi.clearAllMocks()
  upload.error = ref<string | null>(null)
  upload.errorCode = ref<string | null>(null)
  sessionTokenRejected.value = false
  service.getExperimentModels.mockResolvedValue([])
  service.previewUpload.mockResolvedValue(null)
  service.getLumlOrbits.mockResolvedValue([])
  service.getLumlCollections.mockResolvedValue({ items: [], cursor: null })
})

afterEach(() => {
  api.defaults.adapter = undefined
  document.body.innerHTML = ''
})

describe('auth store', () => {
  it('asks for a key when none is set and resolves once one is saved', async () => {
    service.checkAuth.mockResolvedValue({ has_key: false })
    answerApiKey(200)
    const auth = useAuthStore()
    const ensured = auth.ensureAuth()
    await settle()
    expect(auth.apiKeyModalVisible).toBe(true)
    expect(auth.apiKeyReason).toBe('missing')
    await auth.setApiKey('dfs_fake')
    await expect(ensured).resolves.toBe(true)
  })

  it('asks for a new key when LUML rejects the saved one, then runs again', async () => {
    answerApiKey(200)
    const auth = useAuthStore()
    const run = vi.fn().mockRejectedValueOnce(keyRejected()).mockResolvedValueOnce('orgs')
    const result = auth.withApiKey(run)
    await settle()
    expect(auth.apiKeyReason).toBe('invalid')
    expect(auth.apiKeyModalVisible).toBe(true)
    await auth.setApiKey('dfs_fake')
    await expect(result).resolves.toBe('orgs')
    expect(run).toHaveBeenCalledTimes(2)
  })

  it('rejects with a dismissed error when the dialog is closed', async () => {
    const auth = useAuthStore()
    const result = auth.withApiKey(() => Promise.reject(keyMissing()))
    await settle()
    expect(auth.apiKeyReason).toBe('missing')
    auth.hideApiKeyModal()
    const error = await result.catch((e: unknown) => e)
    expect(isApiKeyDismissed(error)).toBe(true)
  })

  it('passes other errors through without the dialog', async () => {
    const auth = useAuthStore()
    const network = new AxiosError('Network Error', 'ERR_NETWORK')
    await expect(auth.withApiKey(() => Promise.reject(network))).rejects.toBe(network)
    expect(auth.apiKeyModalVisible).toBe(false)
  })
})

describe('API key dialog', () => {
  function mountDialog() {
    const auth = useAuthStore()
    auth.showApiKeyModal()
    const wrapper = mount(ApiKeyModal, { attachTo: document.body })
    return { auth, wrapper }
  }

  async function save(key: string) {
    const input = document.body.querySelector('input') as HTMLInputElement
    input.value = key
    input.dispatchEvent(new Event('input'))
    await settle()
    const button = [...document.body.querySelectorAll('button')].find((b) =>
      /Add key|Save changes/.test(b.textContent ?? ''),
    ) as HTMLButtonElement
    button.click()
    await settle()
  }

  it('shows a missing key on blur and clears the error while typing', async () => {
    const { wrapper } = mountDialog()
    await settle()
    const body = new DOMWrapper(document.body)
    const input = body.get('input')
    expect(body.find('[role=alert]').exists()).toBe(false)
    await input.trigger('blur')
    expect(body.get('[role=alert]').text()).toBe('API key is required')
    await input.setValue('example')
    expect(body.find('[role=alert]').exists()).toBe(false)
    wrapper.unmount()
  })

  it('shows a rejected key inline, stays open and keeps the session', async () => {
    answerApiKey(422, { code: LUML_API_KEY_INVALID, message: 'LUML API key is not valid' })
    const { auth } = mountDialog()
    await settle()
    await save('dfs_fake_key_for_repro')
    expect(document.body.textContent).toContain('LUML API key is not valid')
    expect(auth.apiKeyModalVisible).toBe(true)
    expect(sessionTokenRejected.value).toBe(false)
  })

  it('closes after saving a valid key', async () => {
    answerApiKey(200)
    service.checkAuth.mockResolvedValue({ has_key: true })
    const { auth } = mountDialog()
    await settle()
    await save('dfs_fake_valid')
    expect(auth.apiKeyModalVisible).toBe(false)
    expect(auth.isAuthenticated).toBe(true)
  })

  it('still reports a refused session token', async () => {
    answerApiKey(401, 'Invalid or missing Flow session token')
    mountDialog()
    await settle()
    await save('dfs_fake')
    expect(sessionTokenRejected.value).toBe(true)
  })

  it.each([
    ['missing', 'A LUML API key is needed to upload.'],
    ['invalid', 'The saved LUML API key is not valid.'],
  ] as const)('says why it opened for an upload (%s key)', async (reason, line) => {
    const auth = useAuthStore()
    void auth.requestApiKey(reason)
    mount(ApiKeyModal, { attachTo: document.body })
    await settle()
    expect(document.body.textContent).toContain(line)
  })
})

describe('Upload to LUML button', () => {
  function mountButton() {
    return mount(UploadButton, {
      props: { experimentId: 'exp' },
      global: { stubs: { UploadModal: true } },
    })
  }

  it('opens the upload dialog once a missing key is saved', async () => {
    service.checkAuth.mockResolvedValue({ has_key: false })
    answerApiKey(200)
    const wrapper = mountButton()
    await wrapper.find('button').trigger('click')
    await settle()
    const auth = useAuthStore()
    expect(auth.apiKeyReason).toBe('missing')
    expect(wrapper.findComponent({ name: 'UploadModal' }).attributes('visible')).toBe('false')
    await auth.setApiKey('dfs_fake')
    await settle()
    expect(wrapper.findComponent({ name: 'UploadModal' }).attributes('visible')).toBe('true')
    expect(toast.add).not.toHaveBeenCalled()
  })

  it('does nothing when the key dialog is closed', async () => {
    service.checkAuth.mockResolvedValue({ has_key: false })
    const wrapper = mountButton()
    await wrapper.find('button').trigger('click')
    await settle()
    useAuthStore().hideApiKeyModal()
    await settle()
    expect(wrapper.findComponent({ name: 'UploadModal' }).attributes('visible')).toBe('false')
    expect(toast.add).not.toHaveBeenCalled()
  })

  it('keeps the toast for other errors', async () => {
    service.checkAuth.mockRejectedValue(new AxiosError('Network Error', 'ERR_NETWORK'))
    const wrapper = mountButton()
    await wrapper.find('button').trigger('click')
    await settle()
    expect(toast.add).toHaveBeenCalledTimes(1)
    expect(useAuthStore().apiKeyModalVisible).toBe(false)
  })
})

describe('upload dialog', () => {
  async function openModal(props: Record<string, unknown> = { experimentId: 'exp', models: [] }) {
    const wrapper = mount(UploadModal, {
      props: { visible: false, ...props },
      attachTo: document.body,
    })
    await wrapper.setProps({ visible: true })
    await settle()
    return wrapper
  }

  it('asks for a new key when loading organizations is rejected, then loads them', async () => {
    answerApiKey(200)
    service.getLumlOrganizations
      .mockRejectedValueOnce(keyRejected())
      .mockResolvedValueOnce([{ id: 'org', name: 'Org' }])
    await openModal()
    const auth = useAuthStore()
    expect(auth.apiKeyReason).toBe('invalid')
    await auth.setApiKey('dfs_fake')
    await settle()
    expect(service.getLumlOrganizations).toHaveBeenCalledTimes(2)
    expect(toast.add).not.toHaveBeenCalled()
    expect(sessionTokenRejected.value).toBe(false)
  })

  it('shows no toast when the key dialog is closed', async () => {
    service.getLumlOrganizations.mockRejectedValue(keyMissing())
    await openModal()
    const auth = useAuthStore()
    expect(auth.apiKeyReason).toBe('missing')
    auth.hideApiKeyModal()
    await settle()
    expect(toast.add).not.toHaveBeenCalled()
    expect(service.getLumlOrganizations).toHaveBeenCalledTimes(1)
  })

  it('keeps the toast for a server error', async () => {
    service.getLumlOrganizations.mockRejectedValue(failure(503, 'LUML is not reachable'))
    await openModal()
    expect(toast.add).toHaveBeenCalledTimes(1)
    expect(useAuthStore().apiKeyModalVisible).toBe(false)
  })

  const body = new DOMWrapper(document.body)

  async function select(placeholder: string, label: string): Promise<void> {
    await body.get(`[placeholder="${placeholder}"]`).trigger('click')
    await flushPromises()
    const option = body.findAll('[role=option]').find((item) => item.text() === label)
    expect(option, label).toBeDefined()
    await option!.trigger('click')
    await flushPromises()
  }

  async function chooseDestination(): Promise<void> {
    await select('Select organization', 'Org')
    await select('Select orbit', 'Orbit')
    await select('Select collection', 'Collection')
    await body.get('input[name=name]').setValue('model')
  }

  it('associates the Zod errors with their fields and blocks invalid submissions', async () => {
    service.getLumlOrganizations.mockResolvedValue([])
    await openModal()
    await body.get('textarea').setValue('x')
    await body.get('#upload-form').trigger('submit')
    await vi.waitFor(() => {
      for (const [selector, message] of [
        ['[placeholder="Select organization"]', 'Organization is required'],
        ['textarea', 'Description must be at least 3 characters if not empty'],
      ] as const) {
        const input = body.get(selector)
        expect(input.attributes('aria-invalid')).toBe('true')
        expect(document.getElementById(input.attributes('aria-describedby')!)?.textContent).toBe(
          message,
        )
      }
    })
    expect(upload.follow).not.toHaveBeenCalled()
  })

  it('pages past incompatible collections after reaching the end of a full list', async () => {
    service.getLumlOrganizations.mockResolvedValue([{ id: 'org', name: 'Org' }])
    service.getLumlOrbits.mockResolvedValue([{ id: 'orbit', name: 'Orbit' }])
    const items = Array.from({ length: 20 }, (_, index) => ({
      id: String(index),
      name: `Collection ${index}`,
      type: 'mixed',
      tags: [],
    }))
    service.getLumlCollections
      .mockResolvedValueOnce({ items, cursor: 'middle' })
      .mockResolvedValueOnce({ items: [{ id: 'skip', type: 'dataset' }], cursor: 'last' })
      .mockResolvedValueOnce({ items: [{ id: 'last', name: 'Last', type: 'mixed' }], cursor: null })
    const wrapper = await openModal()
    await select('Select organization', 'Org')
    await select('Select orbit', 'Orbit')
    const collections = wrapper.getComponent(CollectionField).getComponent(LuiSelect)
    expect(collections.props('options')).toHaveLength(20)
    collections.vm.$emit('loadMore')
    await settle()
    expect(collections.props('options')).toHaveLength(21)
    expect(service.getLumlCollections).toHaveBeenLastCalledWith({
      organization_id: 'org',
      orbit_id: 'orbit',
      limit: 20,
      cursor: 'last',
    })
  })

  it('clears an incompatible destination when the upload type changes', async () => {
    service.getLumlOrganizations.mockResolvedValue([{ id: 'org', name: 'Org' }])
    service.getLumlOrbits.mockResolvedValue([{ id: 'orbit', name: 'Orbit' }])
    service.getLumlCollections.mockResolvedValue({
      items: [{ id: 'collection', type: 'model', name: 'Collection', tags: [] }],
      cursor: null,
    })
    await openModal({ experimentId: 'exp', models: [{ id: 'model' }] })
    await chooseDestination()
    await body
      .findAll('button')
      .find((button) => button.text() === 'Experiment')!
      .trigger('click')
    await body.get('#upload-form').trigger('submit')
    await vi.waitFor(() => expect(body.text()).toContain('Collection is required'))
    expect(upload.follow).not.toHaveBeenCalled()
  })

  function mockDestination(): void {
    service.getLumlOrganizations.mockResolvedValue([{ id: 'org', name: 'Org' }])
    service.getLumlOrbits.mockResolvedValue([{ id: 'orbit', name: 'Orbit' }])
    service.getLumlCollections.mockResolvedValue({
      items: [{ id: 'collection', name: 'Collection', type: 'mixed', tags: [] }],
      cursor: null,
    })
  }

  async function submitUpload(count: number): Promise<void> {
    await body.get('#upload-form').trigger('submit')
    await vi.waitFor(() => expect(upload.follow).toHaveBeenCalledTimes(count))
  }

  it('offers the chain only by opt-in and totals just the remaining transfers', async () => {
    mockDestination()
    service.previewUpload.mockResolvedValue({
      missing: null,
      items: [
        { name: 'Alpha', uploaded: true, kinds: [], size: 0 },
        { name: 'Beta', uploaded: false, kinds: ['model'], size: 2000 },
        { name: 'Gamma', uploaded: false, kinds: ['experiment'], size: 3000 },
      ],
    })
    await openModal()
    await chooseDestination()
    await submitUpload(1)
    await upload.follow.mock.calls[0]![0]()
    expect(service.uploadArtifact).toHaveBeenCalledWith(
      expect.objectContaining({ include_ancestors: false }),
    )
    const toggle = document.querySelector<HTMLButtonElement>('#include-ancestors')!
    expect(toggle.getAttribute('aria-checked')).toBe('false')
    toggle.click()
    await settle()
    expect(document.body.textContent).toContain('Already uploaded')
    expect(document.body.textContent).toContain('2 KB')
    expect(document.body.textContent).toContain('3 KB')
    expect(document.body.textContent).toContain('5 KB')
    await submitUpload(2)
    await upload.follow.mock.calls[1]![0]()
    expect(service.uploadArtifact).toHaveBeenCalledWith(
      expect.objectContaining({ include_ancestors: true, upload_type: 'auto' }),
    )
  })

  it('counts each snapshot embedded into notebook model outputs and the separate archive', async () => {
    mockDestination()
    service.previewUpload.mockResolvedValue({
      missing: null,
      items: [
        { name: 'First', uploaded: false, kinds: ['experiment'], size: 1000 },
        { name: 'Second', uploaded: false, kinds: ['experiment'], size: 2000 },
      ],
    })
    const publishExperiment = vi.fn()
    await openModal({
      experimentId: 'second',
      models: [],
      modelCount: 2,
      modelOutputSizes: async () => [3000, 4000],
      publishExperiment,
    })
    await chooseDestination()
    await submitUpload(1)
    expect(document.body.textContent).toContain('13 KB')
    document.querySelector<HTMLButtonElement>('#include-ancestors')!.click()
    await settle()
    expect(document.body.textContent).toContain('14 KB')
    await submitUpload(2)
    await upload.follow.mock.calls[1]![0]()
    expect(publishExperiment).toHaveBeenCalledWith(
      expect.anything(),
      expect.objectContaining({ include_ancestors: true }),
    )
  })

  it('explains why the switch is disabled when the immediate parent is missing', async () => {
    mockDestination()
    service.previewUpload.mockResolvedValue({
      missing: 'Parent',
      items: [{ name: 'Gamma', uploaded: false, kinds: ['experiment'], size: 3000 }],
    })
    await openModal()
    await chooseDestination()
    await submitUpload(1)
    expect(document.querySelector<HTMLButtonElement>('#include-ancestors')?.disabled).toBe(true)
    expect(document.body.textContent).toContain('Parent is not in this tracker')
  })

  it('sends the upload again once a rejected key is replaced', async () => {
    answerApiKey(200)
    service.getLumlOrganizations.mockResolvedValue([{ id: 'org', name: 'Org' }])
    const publish = vi.fn().mockResolvedValue({ job_id: 'job' })
    service.getLumlOrbits.mockResolvedValue([{ id: 'orbit', name: 'Orbit' }])
    service.getLumlCollections.mockResolvedValue({
      items: [{ id: 'collection', type: 'mixed', name: 'Collection', tags: [] }],
      cursor: null,
    })
    await openModal({ publish })
    await chooseDestination()
    await body.get('#upload-form').trigger('submit')
    await vi.waitFor(() => expect(upload.follow).toHaveBeenCalledTimes(1))
    upload.errorCode.value = LUML_API_KEY_INVALID
    upload.error.value = 'LUML API key is not valid'
    await settle()
    const auth = useAuthStore()
    expect(auth.apiKeyReason).toBe('invalid')
    await auth.setApiKey('dfs_fake')
    await settle()
    expect(upload.follow).toHaveBeenCalledTimes(2)
    await upload.follow.mock.calls[1]![0]()
    expect(publish).toHaveBeenCalledTimes(1)
    expect(toast.add).not.toHaveBeenCalled()
  })

  it('keeps the toast for an upload that fails for another reason', async () => {
    service.getLumlOrganizations.mockResolvedValue([])
    await openModal()
    upload.error.value = 'bucket refused'
    await settle()
    expect(toast.add).toHaveBeenCalledTimes(1)
    expect(useAuthStore().apiKeyModalVisible).toBe(false)
  })

  it('offers no upload type for an experiment with no models', async () => {
    service.getLumlOrganizations.mockResolvedValue([{ id: 'org', name: 'Org' }])
    await openModal({ experimentId: 'exp', models: [] })
    expect(document.querySelector('[data-testid="upload-experiment-only"]')).not.toBeNull()
    expect(body.find('[aria-label="Upload type"]').exists()).toBe(false)
  })

  it('fetches the models before deciding, and offers the types when there are some', async () => {
    service.getLumlOrganizations.mockResolvedValue([{ id: 'org', name: 'Org' }])
    service.getExperimentModels.mockResolvedValue([{ id: 'm1', name: 'model' }])
    await openModal({ experimentId: 'exp' })
    expect(document.querySelector('[data-testid="upload-experiment-only"]')).toBeNull()
    expect(body.get('[aria-label="Upload type"]').text()).toContain('Model')
  })
})
