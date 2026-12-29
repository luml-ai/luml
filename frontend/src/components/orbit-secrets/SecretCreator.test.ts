import { LuiTagsInput } from '@luml/lui'
import { enableAutoUnmount, mount } from '@vue/test-utils'
import { afterEach, beforeEach, expect, it, vi } from 'vitest'
import SecretCreator from './SecretCreator.vue'

const addSecret = vi.hoisted(() => vi.fn())
const toastAdd = vi.hoisted(() => vi.fn())
vi.mock('@/stores/orbit-secrets', () => ({
  useSecretsStore: () => ({ addSecret, existingTags: ['production'] }),
}))
vi.mock('@/stores/orbits', () => ({
  useOrbitsStore: () => ({ currentOrbitDetails: { organization_id: 'org', id: 'orbit' } }),
}))
vi.mock('@luml/lui', async (importOriginal) => ({
  ...(await importOriginal<typeof import('@luml/lui')>()),
  useToast: () => ({ add: toastAdd }),
}))

enableAutoUnmount(afterEach)

beforeEach(() => {
  vi.useFakeTimers({ toFake: ['setTimeout', 'clearTimeout'] })
})
afterEach(() => {
  vi.useRealTimers()
})

function mountCreator() {
  return mount(SecretCreator, {
    props: { visible: true },
    global: {
      stubs: { LuiDialog: { props: ['visible'], template: '<div v-if="visible"><slot /></div>' } },
    },
  })
}

it('validates required fields and clears errors when reopened', async () => {
  const wrapper = mountCreator()
  await wrapper.get('#value').setValue('   ')
  await wrapper.get('form').trigger('submit')
  await vi.runAllTimersAsync()
  expect(wrapper.text()).toContain('Name is required')
  expect(wrapper.text()).toContain('Secret value is required')
  expect(addSecret).not.toHaveBeenCalled()

  await wrapper.setProps({ visible: false })
  await wrapper.setProps({ visible: true })
  expect(wrapper.get<HTMLInputElement>('#value').element.value).toBe('')
  expect(wrapper.text()).not.toContain('Secret value is required')
})

it('preserves key whitespace and submits selected tags for the current orbit', async () => {
  const wrapper = mountCreator()
  await wrapper.get('#name').setValue('API_KEY')
  await wrapper.get('#value').setValue(' key ')
  const tags = wrapper.getComponent(LuiTagsInput)
  expect(tags.props('items')).toEqual(['production'])
  tags.vm.$emit('update:modelValue', ['production', 'new'])
  await wrapper.get('form').trigger('submit')
  await vi.runAllTimersAsync()
  expect(addSecret).toHaveBeenCalledExactlyOnceWith('org', 'orbit', {
    name: 'API_KEY',
    value: ' key ',
    tags: ['production', 'new'],
  })
  expect(wrapper.emitted('update:visible')).toEqual([[false]])
})

it('keeps the form open if saving to the specified orbit fails', async () => {
  addSecret.mockRejectedValueOnce(new Error('Failed to create secret'))
  const wrapper = mountCreator()
  await wrapper.setProps({ organizationId: 'other-org', orbitId: 'other-orbit' })
  await wrapper.get('#name').setValue('API_KEY')
  await wrapper.get('#value').setValue('key')
  await wrapper.get('form').trigger('submit')
  await vi.runAllTimersAsync()
  expect(addSecret).toHaveBeenCalledWith('other-org', 'other-orbit', expect.anything())
  expect(toastAdd).toHaveBeenCalledWith(expect.objectContaining({ severity: 'error' }))
  expect(wrapper.emitted('update:visible')).toBeUndefined()
})
