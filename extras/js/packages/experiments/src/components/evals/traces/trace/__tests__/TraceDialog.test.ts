import { afterEach, beforeEach, describe, expect, it, vi } from 'vitest'
import { enableAutoUnmount, flushPromises, mount } from '@vue/test-utils'
import { createPinia } from 'pinia'
import { createApp } from 'vue'
import { LuiServices } from '@luml/lui'
import type { ExperimentSnapshotProvider, SpanPayload, TraceSpan } from '@/interfaces/interfaces'
import { useEvalsStore } from '@/store/evals'
import { mockVirtualLayout } from '@/components/ui/__tests__/virtualLayout'
import { closeNestedViewer } from '../../__tests__/closeNestedViewer'
import TraceDialog from '../TraceDialog.vue'
import TraceSpanRow from '../TraceSpan.vue'
import { makeSpan } from './spanFactory'

enableAutoUnmount(afterEach)

let getSpanPayload: ReturnType<typeof vi.fn>

function setupProvider(getPayload: (spanId: string) => Promise<SpanPayload>) {
  getSpanPayload = vi.fn((_modelId: string, _traceId: string, spanId: string) => getPayload(spanId))
  const provider = { getSpanAnnotations: vi.fn(async () => []), getSpanPayload }
  useEvalsStore().setProvider(provider as unknown as ExperimentSnapshotProvider)
}

function mountDialog(tree: TraceSpan[]) {
  return mount(TraceDialog, {
    props: {
      visible: true,
      tree,
      count: tree.length,
      maxSpanTime: 1000,
      minSpanTime: 0,
      artifactId: 'model-1',
      traceId: 't1',
    },
    global: {
      plugins: [LuiServices],
      stubs: { AnnotationsButton: true, AnnotationsView: true },
    },
  })
}

function payload(attributes: Record<string, string>): SpanPayload {
  return { attributes: JSON.stringify(attributes), events: null, links: null, status_message: null }
}

beforeEach(() => {
  mockVirtualLayout(670)
  createApp({}).use(LuiServices).use(createPinia())
})

afterEach(() => {
  vi.restoreAllMocks()
})

describe('TraceDialog', () => {
  it('fetches a failed span payload again when the selected span is clicked again', async () => {
    let fail = true
    setupProvider(async (spanId) => {
      if (fail) throw new Error('read failed')
      return payload({ loaded: `value of ${spanId}` })
    })
    const wrapper = mountDialog([
      makeSpan('s1', { attributes: null as unknown as string, payloadLoaded: false }),
    ])
    await flushPromises()
    expect(document.body.textContent).toContain('Cannot load span data.')

    fail = false
    await wrapper.findComponent(TraceSpanRow).trigger('click')
    await flushPromises()

    expect(getSpanPayload).toHaveBeenCalledTimes(2)
    expect(document.body.textContent).not.toContain('Cannot load span data.')
    expect(document.body.textContent).toContain('value of s1')
  })

  it('does not fetch again when a loaded span is clicked again', async () => {
    setupProvider(async (spanId) => payload({ loaded: `value of ${spanId}` }))
    const wrapper = mountDialog([
      makeSpan('s1', { attributes: null as unknown as string, payloadLoaded: false }),
    ])
    await flushPromises()

    await wrapper.findComponent(TraceSpanRow).trigger('click')
    await flushPromises()

    expect(getSpanPayload).toHaveBeenCalledTimes(1)
    expect(document.body.textContent).toContain('value of s1')
  })

  it('keeps Escape from closing the trace while a value viewer is open', async () => {
    setupProvider(async () => payload({}))
    const wrapper = mountDialog([
      makeSpan('s1', { attributes: JSON.stringify({ big: 'x'.repeat(3_000) }) }),
    ])
    await flushPromises()
    await closeNestedViewer(wrapper)
  })
})
