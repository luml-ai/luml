import { afterEach, beforeEach, describe, expect, it, vi } from 'vitest'
import { enableAutoUnmount, flushPromises, mount } from '@vue/test-utils'
import { createPinia } from 'pinia'
import { createApp } from 'vue'
import { LuiServices, LuiSelect } from '@luml/lui'
import { mockVirtualLayout } from '@/components/ui/__tests__/virtualLayout'
import type { EvalsInfo, ExperimentSnapshotProvider } from '@/interfaces/interfaces'
import { useEvalsStore } from '@/store/evals'
import TracesDialog from '../TracesDialog.vue'
import { closeNestedViewer } from './closeNestedViewer'

enableAutoUnmount(afterEach)

beforeEach(() => {
  mockVirtualLayout(670)
  createApp({}).use(LuiServices).use(createPinia())
})

afterEach(() => {
  vi.restoreAllMocks()
})

function evaluation(modelId: string): EvalsInfo {
  return {
    id: 'one',
    dataset_id: 'dataset',
    modelId,
    inputs: { input: modelId },
    outputs: {},
    refs: {},
    scores: {},
    metadata: {},
    annotations: null,
  }
}

function mountDialog(data: EvalsInfo[]) {
  const store = useEvalsStore()
  store.setProvider({
    getTraceId: async () => null,
    getEvalAnnotations: async () => [],
    getEvalById: async (modelId: string, id: string) => ({ ...evaluation(modelId), id }),
  } as unknown as ExperimentSnapshotProvider)
  store.setCurrentEvalData(data)
  return mount(TracesDialog, {
    props: { visible: true, modelsInfo: {} },
    global: {
      plugins: [LuiServices],
      stubs: { EvalsScoresSingle: true, AnnotationsButton: true },
    },
  })
}

describe('TracesDialog', () => {
  it.each(['inputs', 'outputs', 'refs'] as const)(
    'closes the expanded %s value with Escape before closing the evaluation',
    async (panel) => {
      const row = evaluation('model')
      row[panel] = { value: 'example\n'.repeat(1000) }
      const wrapper = mountDialog([row])
      await flushPromises()
      expect(document.querySelector('[role="dialog"]')?.getAttribute('aria-modal')).toBe('false')
      await closeNestedViewer(wrapper)
    },
  )

  it('switches inputs between compared models', async () => {
    const wrapper = mountDialog([evaluation('first'), evaluation('second')])
    await flushPromises()
    expect(document.body.textContent).toContain('first')
    wrapper.getComponent(LuiSelect).vm.$emit('update:modelValue', 'second')
    await flushPromises()
    expect(document.body.textContent).toContain('second')
    expect(document.body.textContent).not.toContain('first')
  })

  it('requests the evaluation selected on the tabs', async () => {
    useEvalsStore().setEvalsIdsList(['one', 'two'])
    mountDialog([evaluation('model')])
    await flushPromises()
    document
      .querySelectorAll<HTMLElement>('[role="tab"]')[1]!
      .dispatchEvent(new MouseEvent('mousedown'))
    await flushPromises()
    expect(useEvalsStore().currentEvalId).toBe('two')
  })
})
