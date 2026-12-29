import { enableAutoUnmount, flushPromises, mount } from '@vue/test-utils'
import { afterEach, beforeEach, expect, it, vi } from 'vitest'
import { LuiSelect } from '@luml/lui'
import ModelSelect from './ModelSelect.vue'

const mocks = vi.hoisted(() => ({
  getArtifact: vi.fn(),
  getOrbitArtifacts: vi.fn(),
  toast: vi.fn(),
}))

vi.mock('@/stores/artifacts', () => ({
  useArtifactsStore: () => ({ getArtifact: mocks.getArtifact }),
}))
vi.mock('@/lib/api', () => ({
  api: { artifacts: { getOrbitArtifacts: mocks.getOrbitArtifacts } },
}))
vi.mock('@luml/lui', async (importOriginal) => ({
  ...(await importOriginal<typeof import('@luml/lui')>()),
  useToast: () => ({ add: mocks.toast }),
}))

enableAutoUnmount(afterEach)
beforeEach(() => {
  vi.resetAllMocks()
  vi.stubGlobal('matchMedia', () => ({
    matches: false,
    addEventListener: vi.fn(),
    removeEventListener: vi.fn(),
  }))
})
afterEach(() => vi.unstubAllGlobals())

const initialModel = { id: 'selected-model', name: 'Selected model' }
const firstPage = Array.from({ length: 20 }, (_, index) => ({
  id: `model-${index}`,
  name: `Model ${index}`,
}))

function mountSelect(collectionId: string | null = 'collection') {
  mocks.getArtifact.mockResolvedValue(initialModel)
  return mount(ModelSelect, {
    props: {
      disabled: true,
      organizationId: 'org',
      orbitId: 'orbit',
      collectionId,
      initialModelId: initialModel.id,
      modelValue: initialModel.id,
    },
  })
}

it('displays the initial model when it is outside the first page', async () => {
  mocks.getOrbitArtifacts.mockResolvedValue({ items: firstPage, cursor: 'next' })
  const wrapper = mountSelect()
  await flushPromises()

  expect(mocks.getOrbitArtifacts).toHaveBeenCalled()
  expect(
    wrapper
      .getComponent(LuiSelect)
      .props('options')
      .map(({ value, label }) => ({ id: value, name: label })),
  ).toEqual([...firstPage, initialModel])
  expect(wrapper.get<HTMLInputElement>('input[role="combobox"]').element.value).toBe(
    initialModel.name,
  )
})

it('loads the next model page when the virtualized select reaches the end', async () => {
  mocks.getOrbitArtifacts
    .mockResolvedValueOnce({ items: firstPage, cursor: 'next' })
    .mockResolvedValueOnce({ items: [{ id: 'later', name: 'Later model' }], cursor: null })
  const wrapper = mountSelect()
  await flushPromises()
  const select = wrapper.getComponent(LuiSelect)
  expect(select.props('itemSize')).toBe(38)
  select.vm.$emit('loadMore')
  await flushPromises()
  expect(mocks.getOrbitArtifacts.mock.calls[1][2].cursor).toBe('next')
  expect(select.props('options').at(-1)).toEqual({ value: 'later', label: 'Later model' })
  select.vm.$emit('loadMore')
  await flushPromises()
  expect(mocks.getOrbitArtifacts).toHaveBeenCalledTimes(2)
})

it('does not duplicate an initial model already in the first page', async () => {
  mocks.getOrbitArtifacts.mockResolvedValue({ items: [initialModel], cursor: null })
  const wrapper = mountSelect()
  await flushPromises()

  expect(
    wrapper
      .getComponent(LuiSelect)
      .props('options')
      .map(({ value, label }) => ({ id: value, name: label })),
  ).toEqual([initialModel])
  expect(wrapper.get<HTMLInputElement>('input[role="combobox"]').element.value).toBe(
    initialModel.name,
  )
})

it('displays the initial model without a collection', async () => {
  const wrapper = mountSelect(null)
  await flushPromises()

  expect(mocks.getOrbitArtifacts).not.toHaveBeenCalled()
  expect(wrapper.get<HTMLInputElement>('input[role="combobox"]').element.value).toBe(
    initialModel.name,
  )
})

it('loads the first page and reports a failed initial model load', async () => {
  mocks.getArtifact.mockRejectedValueOnce(new Error('Model unavailable'))
  mocks.getOrbitArtifacts.mockResolvedValue({ items: firstPage, cursor: 'next' })
  const wrapper = mountSelect()
  await flushPromises()

  expect(
    wrapper
      .getComponent(LuiSelect)
      .props('options')
      .map(({ value, label }) => ({ id: value, name: label })),
  ).toEqual(firstPage)
  expect(mocks.toast).toHaveBeenCalledExactlyOnceWith(
    expect.objectContaining({ severity: 'error', detail: 'Model unavailable' }),
  )
})

it('shows the selected model from the first page when its own request fails', async () => {
  mocks.getArtifact.mockRejectedValueOnce(new Error('Model unavailable'))
  mocks.getOrbitArtifacts.mockResolvedValue({ items: [initialModel], cursor: null })
  const wrapper = mountSelect()
  await flushPromises()

  expect(wrapper.get<HTMLInputElement>('input[role="combobox"]').element.value).toBe(
    initialModel.name,
  )
})

it('keeps the initial model and reports a failed first page load', async () => {
  mocks.getOrbitArtifacts.mockRejectedValue(new Error('Models unavailable'))
  const wrapper = mountSelect()
  await flushPromises()

  expect(wrapper.get<HTMLInputElement>('input[role="combobox"]').element.value).toBe(
    initialModel.name,
  )
  expect(mocks.toast).toHaveBeenCalledWith(
    expect.objectContaining({ severity: 'error', detail: 'Models unavailable' }),
  )
})
