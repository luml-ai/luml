import { afterEach, expect, it, vi } from 'vitest'
import { defineComponent, h } from 'vue'
import { enableAutoUnmount, flushPromises, mount } from '@vue/test-utils'
import { createPinia } from 'pinia'
import PrimeVue from 'primevue/config'
import ConfirmationService from 'primevue/confirmationservice'
import ToastService from 'primevue/toastservice'
import { LuiServices } from '@luml/lui'
import {
  TracesDialog,
  useAnnotationsStore,
  useEvalsStore,
  type ExperimentSnapshotProvider,
} from '@luml/experiments'
import App from '../App.vue'

vi.mock('../templates/AppTemplate.vue', () => ({ default: { template: '<slot />' } }))
vi.mock('vue-router', async (original) => ({
  ...(await original<typeof import('vue-router')>()),
  useRouter: () => ({}),
}))
vi.mock('../stores/theme', () => ({ useThemeStore: () => ({ checkTheme: vi.fn() }) }))
vi.mock('../hooks/useAppScrollbarFix', () => ({ useAppScrollbarFix: vi.fn() }))

enableAutoUnmount(afterEach)
afterEach(() => vi.unstubAllGlobals())

it('opens one lui confirmation for an eval annotation while PrimeVue is active', async () => {
  vi.stubGlobal(
    'ResizeObserver',
    class {
      observe(): void {}
      unobserve(): void {}
      disconnect(): void {}
    },
  )
  const evalView = defineComponent({
    setup() {
      const store = useEvalsStore()
      store.setProvider({
        getTraceId: async () => null,
        getEvalAnnotations: async () => [
          {
            id: 'a',
            name: 'Accuracy',
            annotation_kind: 'feedback',
            value_type: 'bool',
            value: true,
            user: 'Reviewer',
            created_at: '2025-01-01T00:00:00Z',
            rationale: null,
          },
        ],
      } as unknown as ExperimentSnapshotProvider)
      store.setCurrentEvalData([
        {
          id: 'one',
          dataset_id: 'data',
          modelId: 'model',
          inputs: {},
          outputs: { answer: 42 },
          refs: {},
          scores: {},
          metadata: {},
          annotations: null,
        },
      ])
      useAnnotationsStore().allowEdit()
      return () => h(TracesDialog, { visible: true, modelsInfo: {} })
    },
  })
  mount(App, {
    attachTo: document.body,
    global: {
      plugins: [
        createPinia(),
        LuiServices,
        [PrimeVue, { unstyled: true }],
        ConfirmationService,
        ToastService,
      ],
      stubs: { RouterView: evalView },
    },
  })
  await flushPromises()
  document.querySelector<HTMLButtonElement>('.model-info .header-right button')!.click()
  await flushPromises()
  document.querySelector<HTMLButtonElement>('[aria-label="Annotation options"]')!.click()
  await flushPromises()
  const items = Array.from(document.querySelectorAll<HTMLElement>('[role="menuitem"]'))
  items.find((item) => item.textContent?.trim() === 'Delete')!.click()
  await flushPromises()
  const dialogs = document.querySelectorAll('[role="alertdialog"]')
  expect(dialogs).toHaveLength(1)
  expect(dialogs[0].classList.contains('lui-confirm')).toBe(true)
  expect(dialogs[0].textContent).toContain('Delete Accuracy?')
})
