import { enableAutoUnmount, mount } from '@vue/test-utils'
import { afterEach, beforeEach, describe, expect, it, vi } from 'vitest'
import PrimeVue from 'primevue/config'
import { Button, Checkbox, InputText, Select } from 'primevue'
import ProviderSettings from './ProviderSettings.vue'
import { LocalStorageService } from '@/utils/services/LocalStorageService'
import { getProviders, loadProviders } from '@/lib/promt-fusion/prompt-fusion.data'
import { ProvidersEnum } from '@/lib/promt-fusion/prompt-fusion.interfaces'

vi.mock('@/utils/services/SecretCipherService')

enableAutoUnmount(afterEach)

function mountSettings() {
  return mount(ProviderSettings, {
    props: {
      providerName: 'OpenAI',
      providerIcon: 'openai.svg',
      modelValue: true,
      settings: [
        {
          id: 'apiKey',
          label: 'API Key',
          placeholder: '',
          required: true,
          value: 'test-memory-key',
        },
      ],
    },
    global: {
      plugins: [PrimeVue],
      components: {
        'd-button': Button,
        'd-checkbox': Checkbox,
        'd-input-text': InputText,
        'd-select': Select,
      },
      stubs: { 'd-dialog': { template: '<div><slot /><slot name="footer" /></div>' } },
    },
  })
}

describe('provider API key storage', () => {
  beforeEach(() => {
    localStorage.clear()
  })

  it('removes stored API keys on opt-out while preserving nonsecret settings and session values', async () => {
    LocalStorageService.set('providersSettings', {
      saveApiKeys: true,
      openAi: { apiKey: 'test-stored-key' },
      custom: { apiKey: 'another-test-key', apiBase: 'https://gateway.test/v1' },
    })
    const wrapper = mountSettings()
    await wrapper.get('input[type="checkbox"]').setValue(false)

    expect(LocalStorageService.get('providersSettings')).toEqual({
      saveApiKeys: false,
      openAi: {},
      custom: { apiBase: 'https://gateway.test/v1' },
    })
    expect(wrapper.get<HTMLInputElement>('input[type="password"]').element.value).toBe(
      'test-memory-key',
    )
    await wrapper.get('button').trigger('click')
    expect(wrapper.emitted('save')?.[0][0]).toEqual([
      expect.objectContaining({ id: 'apiKey', value: 'test-memory-key' }),
    ])

    await wrapper.get('input[type="checkbox"]').setValue(true)
    expect(LocalStorageService.get('providersSettings')?.openAi?.apiKey).toBeUndefined()
  })

  it.each([false, undefined])(
    'cleans up legacy stored keys when storage is disabled (%s)',
    (saveApiKeys) => {
      LocalStorageService.set('providersSettings', {
        saveApiKeys,
        openAi: { apiKey: 'test-legacy-key' },
      })
      mountSettings()

      expect(LocalStorageService.get('providersSettings')?.openAi?.apiKey).toBeUndefined()
    },
  )

  it('ignores saved API keys when storage is disabled', async () => {
    LocalStorageService.set('providersSettings', {
      saveApiKeys: false,
      openAi: { apiKey: 'test-legacy-key' },
      custom: { apiBase: 'https://gateway.test/v1' },
    })

    const providers = await loadProviders()
    expect(
      providers.find((provider) => provider.id === ProvidersEnum.openAi)?.settings[0].value,
    ).toBe('')
    expect(
      providers
        .find((provider) => provider.id === ProvidersEnum.custom)
        ?.settings.find((setting) => setting.id === 'apiBase')?.value,
    ).toBe('https://gateway.test/v1')
  })

  it('keeps and loads stored API keys while storage is enabled', async () => {
    LocalStorageService.set('providersSettings', {
      saveApiKeys: true,
      openAi: { apiKey: 'test-stored-key' },
    })
    mountSettings()

    const findOpenAi = (providers: ReturnType<typeof getProviders>) =>
      providers.find((provider) => provider.id === ProvidersEnum.openAi)
    expect(findOpenAi(getProviders())?.settings[0].value).toBe('')
    expect(findOpenAi(await loadProviders())?.settings[0].value).toBe('test-stored-key')
    expect(LocalStorageService.get('providersSettings')?.openAi?.apiKey).toMatch(/^enc:v1:/)
  })
})
