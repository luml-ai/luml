import { afterEach, describe, it, expect, vi } from 'vitest'
import { mount, enableAutoUnmount } from '@vue/test-utils'
import { CircleAlert } from '@lucide/vue'
import DynamicMetricsItemContent from '../DynamicMetricsItemContent.vue'

enableAutoUnmount(afterEach)
afterEach(() => vi.useRealTimers())

function mountContent(aggregationSteps: number | null, loading = false) {
  return mount(DynamicMetricsItemContent, {
    props: { title: 'loss', loading, aggregationSteps },
    slots: { default: '<div data-testid="chart" />' },
    global: {
      stubs: {
        UiScalable: { template: '<div><slot /></div>' },
        LuiButton: true,
        LuiProgressSpinner: true,
      },
    },
  })
}

describe('DynamicMetricsItemContent aggregated warning', () => {
  it('explains the aggregation when the data on screen is aggregated', async () => {
    vi.useFakeTimers()
    const wrapper = mountContent(4096)
    expect(wrapper.findComponent(CircleAlert).exists()).toBe(true)
    await wrapper.getComponent(CircleAlert).trigger('pointermove')
    await vi.advanceTimersByTimeAsync(0)
    expect(document.querySelector('[role="tooltip"]')?.textContent).toBe(
      'Each point is an average over up to 4,096 steps. Zoom in to see more detail.',
    )
  })

  it('hides the warning when every point is one logged value', () => {
    const wrapper = mountContent(null)
    expect(wrapper.findComponent(CircleAlert).exists()).toBe(false)
  })
})

describe('DynamicMetricsItemContent loading', () => {
  it('keeps the chart and the fullscreen button while loading and shows a small spinner', () => {
    const wrapper = mountContent(16, true)
    expect(wrapper.find('[data-testid="chart"]').exists()).toBe(true)
    expect(wrapper.findComponent({ name: 'LuiButton' }).exists()).toBe(true)
    expect(wrapper.findComponent({ name: 'LuiProgressSpinner' }).exists()).toBe(true)
  })

  it('shows no spinner once loaded', () => {
    const wrapper = mountContent(16, false)
    expect(wrapper.findComponent({ name: 'LuiProgressSpinner' }).exists()).toBe(false)
  })
})
